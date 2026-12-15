# Widen population counters for production-scale shrimp ponds.
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("operations", "0014_siphon_cycle_scoped_accumulation"),
    ]

    operations = [
        migrations.AlterField(
            model_name="samplingrecord",
            name="population",
            field=models.PositiveBigIntegerField(
                default=0, help_text="Populasi FR = Biomassa FR x Size"
            ),
        ),
        migrations.AlterField(
            model_name="samplingrecord",
            name="population_index",
            field=models.PositiveBigIntegerField(
                default=0, help_text="Populasi Index"
            ),
        ),
        migrations.AlterField(
            model_name="samplingrecord",
            name="stocking_count",
            field=models.PositiveBigIntegerField(default=0, help_text="Tebar"),
        ),
    ]
