import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('questions', '0003_question_search_indexes')]

    operations = [
        migrations.CreateModel(
            name='AnswerNotification',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('email', 'Email'), ('realtime', 'Realtime')], max_length=8)),
                ('next_attempt_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('delivered_at', models.DateTimeField(blank=True, null=True)),
                ('answer', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='questions.answer')),
            ],
            options={
                'constraints': [
                    models.UniqueConstraint(fields=('answer', 'kind'), name='unique_answer_notification'),
                ],
                'indexes': [
                    models.Index(
                        fields=['kind', 'next_attempt_at', 'id'],
                        condition=models.Q(delivered_at__isnull=True),
                        name='pending_answer_notification',
                    ),
                ],
            },
        ),
    ]
