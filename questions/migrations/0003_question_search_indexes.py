from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVector
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('questions', '0002_answer_one_correct_answer_per_question')]

    operations = [
        migrations.AddIndex(
            model_name='question',
            index=GinIndex(SearchVector('title', 'text', config='russian'), name='question_search_ru_gin'),
        ),
        migrations.AddIndex(
            model_name='question',
            index=GinIndex(SearchVector('title', 'text', config='english'), name='question_search_en_gin'),
        ),
    ]
