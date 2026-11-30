from django.db import migrations, models


def number_seats(apps, schema_editor):
    Seat = apps.get_model("core", "Seat")
    for n, seat in enumerate(Seat.objects.order_by("row", "col"), start=1):
        seat.number = n
        seat.save(update_fields=["number"])


class Migration(migrations.Migration):
    dependencies = [("core", "0002_seed_layout")]

    operations = [
        migrations.AddField(
            model_name="seat",
            name="number",
            field=models.PositiveSmallIntegerField(default=0),
            preserve_default=False,
        ),
        migrations.RunPython(number_seats, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="seat",
            name="number",
            field=models.PositiveSmallIntegerField(unique=True),
        ),
        migrations.AddField(
            model_name="seat",
            name="booked_by",
            field=models.CharField(blank=True, max_length=40),
        ),
        migrations.AddField(
            model_name="seat",
            name="booked_until",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
