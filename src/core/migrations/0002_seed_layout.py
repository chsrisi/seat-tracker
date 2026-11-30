from django.db import migrations

from core.layout import seed


def forwards(apps, schema_editor):
    seed(apps.get_model("core", "Table"), apps.get_model("core", "Seat"))


def backwards(apps, schema_editor):
    apps.get_model("core", "Table").objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]
    operations = [migrations.RunPython(forwards, backwards)]
