from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("operations", "0016_sampling_adg_interval_help_text"),
    ]

    operations = [
        migrations.AlterField(
            model_name="samplingrecord",
            name="fcr",
            field=models.DecimalField(
                decimal_places=3,
                default=0,
                help_text=(
                    "FCR interval = tambahan pakan interval / "
                    "(pertambahan biomassa Index + panen interval); "
                    "tidak tersedia pada sampling pertama atau baseline tidak lengkap"
                ),
                max_digits=8,
            ),
        ),
    ]
