from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('talks', '0040_pendingpretalxchange_dismissed_by_admin'),
    ]

    operations = [
        migrations.AlterField(
            model_name='speaker',
            name='avatar',
            field=models.URLField(blank=True, help_text="URL to the speaker's avatar image", max_length=2048),
        ),
        migrations.AlterField(
            model_name='talk',
            name='external_image_url',
            field=models.URLField(blank=True, default='', help_text='URL to an externally hosted image', max_length=2048),
        ),
    ]
