from django.db import migrations, models


def remove_legacy_pond_date_unique_if_present(apps, schema_editor):
    """
    Hapus constraint lama (pond_id, date) hanya jika benar-benar ada.
    Beberapa database pengguna tidak memiliki constraint fisik tersebut,
    walaupun migration state lama masih mencatat unique_together.
    """
    SiphonRecord = apps.get_model("operations", "SiphonRecord")
    table = SiphonRecord._meta.db_table
    expected_columns = ["pond_id", "date"]
    with schema_editor.connection.cursor() as cursor:
        constraints = schema_editor.connection.introspection.get_constraints(
            cursor, table
        )

    for name, details in constraints.items():
        columns = details.get("columns") or []
        if details.get("unique") and len(columns) == 2 and set(columns) == set(expected_columns):
            # Legacy constraint berasal dari unique_together=("pond", "date").
            # alter_unique_together adalah API SchemaEditor yang tepat dan
            # didukung PostgreSQL maupun SQLite (SQLite akan rebuild table).
            schema_editor.alter_unique_together(
                SiphonRecord,
                [("pond", "date")],
                [],
            )
            break


def recalculate_existing_siphon_totals(apps, schema_editor):
    SiphonRecord = apps.get_model("operations", "SiphonRecord")
    db_alias = schema_editor.connection.alias

    groups = SiphonRecord.objects.using(db_alias).values_list(
        "cycle_id", "pond_id"
    ).distinct()

    for cycle_id, pond_id in groups.iterator():
        records = SiphonRecord.objects.using(db_alias).filter(
            cycle_id=cycle_id, pond_id=pond_id
        ).order_by("date", "pk")
        running_total = 0
        for record in records.iterator():
            daily_total = (record.dead_count or 0) + (record.live_count or 0)
            running_total += daily_total
            SiphonRecord.objects.using(db_alias).filter(pk=record.pk).update(
                daily_total=daily_total,
                accumulated_total=running_total,
            )


class Migration(migrations.Migration):
    dependencies = [
        ("operations", "0013_alter_samplingrecord_adg_weekly_and_more"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunPython(
                    remove_legacy_pond_date_unique_if_present,
                    migrations.RunPython.noop,
                ),
                migrations.AddConstraint(
                    model_name="siphonrecord",
                    constraint=models.UniqueConstraint(
                        fields=("cycle", "pond", "date"),
                        name="uniq_siphon_cycle_pond_date",
                    ),
                ),
            ],
            state_operations=[
                migrations.AlterUniqueTogether(
                    name="siphonrecord",
                    unique_together=set(),
                ),
                migrations.AddConstraint(
                    model_name="siphonrecord",
                    constraint=models.UniqueConstraint(
                        fields=("cycle", "pond", "date"),
                        name="uniq_siphon_cycle_pond_date",
                    ),
                ),
            ],
        ),
        migrations.RunPython(
            recalculate_existing_siphon_totals,
            migrations.RunPython.noop,
        ),
    ]
