import json
import time
import requests
from django.conf import settings


# =========================================================
# KONFIGURASI OLLAMA
# =========================================================

def _ollama_url():
    return getattr(
        settings, "OLLAMA_URL", "http://localhost:11434"
    ).rstrip("/")


def _text_model():
    return (
        getattr(settings, "AI_GATEWAY_MODEL", None)
        or getattr(settings, "OLLAMA_MODEL", "llama3.1:8b")
    )


def _vision_model():
    return getattr(settings, "OLLAMA_VISION_MODEL", "qwen2.5vl:7b")


def _timeout(timeout=None):
    return timeout or getattr(settings, "AI_GATEWAY_TIMEOUT", 300)


def _num_ctx(vision=False):
    """Ambil context window dari Django settings, minimal 4096."""
    setting_name = "OLLAMA_VISION_NUM_CTX" if vision else "OLLAMA_NUM_CTX"
    value = getattr(settings, setting_name, 8192)
    try:
        return max(4096, int(value))
    except (TypeError, ValueError):
        return 8192


def _ollama_options(vision=False):
    # Penting: num_ctx harus dikirim pada SETIAP request /api/chat.
    return {"num_ctx": _num_ctx(vision=vision)}


def _check_response(response):
    """Angkat error Ollama beserta pesan aslinya, bukan hanya HTTP 400."""
    if not response.ok:
        try:
            detail = response.json()
        except (ValueError, TypeError):
            detail = response.text
        raise RuntimeError(f"Ollama HTTP {response.status_code}: {detail}")


def _gateway_enabled():
    return bool(getattr(settings, "AI_GATEWAY_URL", "").strip())


def _gateway_headers():
    key = getattr(settings, "AI_GATEWAY_API_KEY", "")
    return {"X-AI-Gateway-Key": key} if key else {}


def active_model():
    return _text_model()


def _copy_messages(messages):
    return [dict(item) for item in (messages or []) if isinstance(item, dict)]


def _estimate_tokens(text):
    """Estimasi konservatif untuk mencegah prompt melampaui context window."""
    if not text:
        return 0
    # Estimasi kasar; tokenisasi tiap model berbeda.
    return max(1, len(str(text)) // 3)


def _message_cost(message):
    content = message.get("content", "")
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False, default=str)
    cost = _estimate_tokens(content)
    # Tool-call arguments juga memakai context.
    if message.get("tool_calls"):
        cost += _estimate_tokens(
            json.dumps(message["tool_calls"], ensure_ascii=False, default=str)
        )
    return cost


def _trim_messages(messages, vision=False, reserve_tokens=700):
    """
    Batasi riwayat sebelum dikirim ke Ollama.
    Mempertahankan system prompt dan pesan terbaru; menghindari 400 context overflow.
    Gambar tidak dihitung sebagai teks karena dikirim pada field images.
    """
    items = _copy_messages(messages)
    if not items:
        return items

    ctx = _num_ctx(vision=vision)
    budget = max(1200, ctx - reserve_tokens)
    system_items = [m for m in items if m.get("role") == "system"]
    other_items = [m for m in items if m.get("role") != "system"]

    system_cost = sum(_message_cost(m) for m in system_items)
    remaining = max(500, budget - system_cost)

    # Ambil pesan dari yang paling baru, jangan memotong pasangan tool call
    # secara sengaja. Jika satu pesan sangat besar, ringkas isi teksnya.
    selected = []
    used = 0
    for msg in reversed(other_items):
        cost = _message_cost(msg)
        if selected and used + cost > remaining:
            continue
        if not selected and cost > remaining:
            msg = dict(msg)
            content = msg.get("content", "")
            if isinstance(content, str):
                max_chars = max(1200, remaining * 3)
                msg["content"] = content[-max_chars:]
            cost = _message_cost(msg)
        if used + cost <= remaining or not selected:
            selected.append(msg)
            used += cost

    selected.reverse()
    return system_items + selected


def _post_chat(payload, timeout):
    response = requests.post(
        f"{_ollama_url()}/api/chat",
        json=payload,
        timeout=(10, timeout),
    )
    _check_response(response)
    result = response.json()
    if result.get("error"):
        raise RuntimeError(result["error"])
    return result


# =========================================================
# STATUS / HEALTH CHECK
# =========================================================

def ollama_health(timeout=3):
    model = active_model()
    vision_model = _vision_model()
    base_url = _ollama_url()
    started = time.perf_counter()

    try:
        response = requests.get(f"{base_url}/api/tags", timeout=timeout)
        _check_response(response)
        latency_ms = round((time.perf_counter() - started) * 1000)
        payload = response.json()
        models = [
            item.get("name")
            for item in payload.get("models", [])
            if item.get("name")
        ]

        # Ollama dapat mengembalikan nama dengan atau tanpa :latest.
        def available(name):
            return name in models or (
                ":" not in name and f"{name}:latest" in models
            )

        text_available = available(model)
        vision_available = available(vision_model)

        return {
            "ok": text_available,
            "status": "online" if text_available else "model_missing",
            "url": base_url,
            "model": model,
            "model_available": text_available,
            "vision_model": vision_model,
            "vision_model_available": vision_available,
            "models": models,
            "model_count": len(models),
            "latency_ms": latency_ms,
            "message": "Ollama online" if text_available else "Model teks belum tersedia",
            "gateway": False,
        }
    except requests.Timeout:
        status, message = "timeout", "Koneksi AI timeout"
    except requests.RequestException as exc:
        status, message = "offline", f"AI tidak dapat dihubungi: {exc}"
    except (ValueError, TypeError) as exc:
        status, message = "error", f"Respons AI tidak valid: {exc}"

    return {
        "ok": False,
        "status": status,
        "url": base_url,
        "model": model,
        "model_available": False,
        "vision_model": vision_model,
        "vision_model_available": False,
        "models": [],
        "model_count": 0,
        "latency_ms": None,
        "message": message,
        "gateway": False,
    }


# =========================================================
# STREAMING CHAT OLLAMA
# =========================================================

def stream_ollama(messages, model=None, images=None, timeout=None):
    """Kirim chat ke Ollama dan yield potongan teks NDJSON."""
    model = model or active_model()
    timeout = _timeout(timeout)
    outgoing = _copy_messages(messages)

    if images:
        user_index = next(
            (i for i in range(len(outgoing) - 1, -1, -1)
             if outgoing[i].get("role") == "user"),
            None,
        )
        if user_index is None:
            raise ValueError("Pesan pengguna untuk gambar tidak ditemukan.")
        outgoing[user_index]["images"] = images

    outgoing = _trim_messages(outgoing, vision=False)

    with requests.post(
        f"{_ollama_url()}/api/chat",
        json={
            "model": model,
            "messages": outgoing,
            "stream": True,
            "think": False,
            "options": _ollama_options(vision=False),
        },
        stream=True,
        timeout=(10, timeout),
    ) as response:
        _check_response(response)
        for raw_line in response.iter_lines(decode_unicode=True):
            if not raw_line:
                continue
            payload = json.loads(raw_line)
            if payload.get("error"):
                raise RuntimeError(payload["error"])
            chunk = (payload.get("message") or {}).get("content", "")
            if chunk:
                yield chunk
            if payload.get("done"):
                break


# =========================================================
# CHAT SEDERHANA
# =========================================================

def ask_ollama(prompt, timeout=120):
    try:
        return "".join(
            stream_ollama([{"role": "user", "content": prompt}], timeout=timeout)
        )
    except Exception as exc:
        return f"Ollama belum tersedia atau gagal dihubungi: {exc}"


# =========================================================
# ANALISIS GAMBAR - QWEN VISION
# =========================================================

def analyze_image_with_vision(messages, images, timeout=300):
    """Analisis gambar dengan Qwen Vision; kirim konteks percakapan minimal."""
    if not images:
        return ""

    outgoing = _copy_messages(messages)
    user_index = next(
        (i for i in range(len(outgoing) - 1, -1, -1)
         if outgoing[i].get("role") == "user"),
        None,
    )
    if user_index is None:
        raise ValueError("Pesan pengguna untuk gambar tidak ditemukan.")

    # Untuk model vision, cukup system prompt dan pertanyaan user terbaru.
    # Riwayat chat lama tidak perlu dikirim karena dapat menghabiskan context.
    latest_user = dict(outgoing[user_index])
    latest_user["images"] = images
    system_items = [m for m in outgoing if m.get("role") == "system"]
    vision_messages = _trim_messages(
        system_items + [latest_user],
        vision=True,
        reserve_tokens=1200,
    )

    result = _post_chat(
        {
            "model": _vision_model(),
            "messages": vision_messages,
            "stream": False,
            "think": False,
            "options": _ollama_options(vision=True),
        },
        _timeout(timeout),
    )

    content = (result.get("message") or {}).get("content", "").strip()
    if not content:
        raise RuntimeError("Qwen Vision tidak menghasilkan analisis gambar.")
    return content


# =========================================================
# NORMALISASI TOOL CALLING
# =========================================================

def _tool_message(response):
    return response.get("message") or {}


def _tool_calls(message):
    calls = message.get("tool_calls") or []
    normalized = []

    for call in calls:
        fn = call.get("function") if isinstance(call, dict) else getattr(call, "function", None)
        if not fn:
            continue

        if isinstance(fn, dict):
            name = fn.get("name")
            args = fn.get("arguments") or {}
        else:
            name = getattr(fn, "name", None)
            args = getattr(fn, "arguments", {}) or {}

        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {}

        if name:
            normalized.append({
                "name": name,
                "arguments": args if isinstance(args, dict) else {},
            })

    return normalized


# =========================================================
# SMART SHRIMP AI AGENT: VISION + DATABASE TOOL CALLING
# =========================================================

def stream_ollama_agent(
    messages,
    model=None,
    images=None,
    timeout=None,
    tools=None,
    execute_tool=None,
    current_cycle_id=None,
    current_pond_id=None,
    max_tool_rounds=6,
):
    """
    Alur:
    1. Gambar dianalisis Qwen Vision secara terpisah.
    2. Hasil analisis visual dimasukkan ke pesan user.
    3. Llama menjalankan tool calling melalui Django.
    4. Riwayat dan hasil tool dibatasi agar tidak melampaui context.
    5. Llama menyusun jawaban akhir.
    """
    model = model or active_model()
    timeout = _timeout(timeout)
    working = _copy_messages(messages)

    # Tahap 1: analisis gambar terpisah dari model teks.
    if images:
        visual_result = analyze_image_with_vision(
            working, images, timeout=timeout
        )

        user_index = next(
            (i for i in range(len(working) - 1, -1, -1)
             if working[i].get("role") == "user"),
            None,
        )
        if user_index is None:
            raise ValueError("Pesan pengguna tidak ditemukan.")

        working[user_index] = dict(working[user_index])
        working[user_index].pop("images", None)
        original_content = working[user_index].get("content", "")
        working[user_index]["content"] = (
            str(original_content)
            + "\n\nHASIL ANALISIS GAMBAR DARI QWEN VISION:\n"
            + visual_result
            + "\n\nGunakan hasil analisis visual tersebut untuk menjawab "
              "pertanyaan pengguna. Gunakan database melalui tool jika diperlukan."
        )

    # Tahap 2: tanpa tool calling.
    if not tools or not execute_tool:
        yield from stream_ollama(working, model=model, timeout=timeout)
        return

    # Tahap 3: tool calling.
    for _ in range(max_tool_rounds):
        request_messages = _trim_messages(
            working, vision=False, reserve_tokens=1200
        )
        result = _post_chat(
            {
                "model": model,
                "messages": request_messages,
                "tools": tools,
                "stream": False,
                "think": False,
                "options": _ollama_options(vision=False),
            },
            timeout,
        )

        message = _tool_message(result)
        calls = _tool_calls(message)

        if not calls:
            # Gunakan riwayat yang sudah dibatasi untuk jawaban final.
            yield from stream_ollama(
                _trim_messages(working, vision=False, reserve_tokens=1200),
                model=model,
                timeout=timeout,
            )
            return

        working.append(message)

        for call in calls:
            tool_result = execute_tool(
                call["name"],
                call["arguments"],
                current_cycle_id=current_cycle_id,
                current_pond_id=current_pond_id,
            )

            tool_content = json.dumps(
                tool_result, ensure_ascii=False, default=str
            )

            # Batasi keluaran tool agar hasil query besar tidak memenuhi context.
            max_tool_chars = 12000
            if len(tool_content) > max_tool_chars:
                tool_content = (
                    tool_content[:max_tool_chars]
                    + "\n[Hasil dipotong karena terlalu panjang. "
                      "Gunakan filter/periode lebih spesifik bila diperlukan.]"
                )

            working.append({
                "role": "tool",
                "tool_name": call["name"],
                "content": tool_content,
            })

    raise RuntimeError(
        "AI mencapai batas putaran tool calling tanpa menghasilkan jawaban final."
    )
