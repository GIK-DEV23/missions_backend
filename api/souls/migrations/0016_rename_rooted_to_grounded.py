from django.db import migrations, models


def rename_rooted(apps, schema_editor):
    Soul = apps.get_model("souls", "Soul")
    Soul.objects.using(schema_editor.connection.alias).filter(status="rooted").update(status="grounded")


def restore_rooted(apps, schema_editor):
    Soul = apps.get_model("souls", "Soul")
    Soul.objects.using(schema_editor.connection.alias).filter(status="grounded").update(status="rooted")


class Migration(migrations.Migration):
    dependencies = [
        ("souls", "0015_soul_church"),
    ]

    operations = [
        migrations.RunPython(rename_rooted, restore_rooted),
        migrations.AlterField(
            model_name="soul",
            name="status",
            field=models.CharField(
                choices=[
                    ("not_yet_saved", "Not yet saved"),
                    ("new_believer", "New believer"),
                    ("growing", "Growing"),
                    ("grounded", "Grounded"),
                    ("in_a_church", "In a church"),
                ],
                default="new_believer",
                max_length=50,
            ),
        ),
    ]
