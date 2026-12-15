from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("operations", "0015_sampling_population_bigint"),
    ]

    operations = [
        migrations.AlterField(
            model_name="samplingrecord",
            name="adg_weekly",
            field=models.DecimalField(
                decimal_places=3,
                default=0,
                help_text="ADG Actual = (ABW Today - ABW Last) / interval hari aktual",
                max_digits=8,
            ),
        ),
    ]
