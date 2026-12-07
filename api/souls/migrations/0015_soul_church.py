from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("souls", "0014_alter_soul_unique_together_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="soul",
            name="church",
            field=models.CharField(
                blank=True,
                help_text="Church this soul is connected to, if known",
                max_length=200,
                null=True,
            ),
        ),
    ]
