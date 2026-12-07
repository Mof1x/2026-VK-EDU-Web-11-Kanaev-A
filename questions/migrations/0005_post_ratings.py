from django.db import migrations, models


SYNC_RATINGS = """
-- Keep the source votes stable until the triggers take over in this migration.
LOCK TABLE questions_questionlike, questions_answerlike IN SHARE ROW EXCLUSIVE MODE;

UPDATE questions_question AS question
SET rating = votes.rating
FROM (
    SELECT question_id, SUM(value) AS rating
    FROM questions_questionlike GROUP BY question_id HAVING SUM(value) <> 0
) AS votes
WHERE question.id = votes.question_id;

UPDATE questions_answer AS answer
SET rating = votes.rating
FROM (
    SELECT answer_id, SUM(value) AS rating
    FROM questions_answerlike GROUP BY answer_id HAVING SUM(value) <> 0
) AS votes
WHERE answer.id = votes.answer_id;

CREATE FUNCTION sync_post_rating() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    post_table text := TG_ARGV[0];
    post_column text := TG_ARGV[1];
    changes text;
BEGIN
    -- Transition tables let a batch of votes update each post only once.
    CASE TG_OP
        WHEN 'INSERT' THEN
            changes := format('SELECT %I AS post_id, value AS delta FROM new_votes', post_column);
        WHEN 'DELETE' THEN
            changes := format('SELECT %I AS post_id, -value AS delta FROM old_votes', post_column);
        WHEN 'UPDATE' THEN
            changes := format(
                'SELECT %1$I AS post_id, value AS delta FROM new_votes UNION ALL '
                'SELECT %1$I AS post_id, -value AS delta FROM old_votes',
                post_column
            );
        WHEN 'TRUNCATE' THEN
            EXECUTE format('UPDATE %I SET rating = 0 WHERE rating <> 0', post_table);
            RETURN NULL;
    END CASE;
    EXECUTE format($sql$
        UPDATE %I AS post
        SET rating = post.rating + votes.delta
        FROM (
            SELECT post_id, SUM(delta) AS delta
            FROM (%s) AS changes
            GROUP BY post_id HAVING SUM(delta) <> 0
        ) AS votes
        WHERE post.id = votes.post_id
    $sql$, post_table, changes);
    RETURN NULL;
END;
$$;

CREATE TRIGGER question_rating_insert AFTER INSERT ON questions_questionlike
    REFERENCING NEW TABLE AS new_votes FOR EACH STATEMENT
    EXECUTE FUNCTION sync_post_rating('questions_question', 'question_id');
CREATE TRIGGER question_rating_delete AFTER DELETE ON questions_questionlike
    REFERENCING OLD TABLE AS old_votes FOR EACH STATEMENT
    EXECUTE FUNCTION sync_post_rating('questions_question', 'question_id');
CREATE TRIGGER question_rating_update AFTER UPDATE ON questions_questionlike
    REFERENCING OLD TABLE AS old_votes NEW TABLE AS new_votes FOR EACH STATEMENT
    EXECUTE FUNCTION sync_post_rating('questions_question', 'question_id');
CREATE TRIGGER question_rating_truncate AFTER TRUNCATE ON questions_questionlike
    FOR EACH STATEMENT EXECUTE FUNCTION sync_post_rating('questions_question', 'question_id');

CREATE TRIGGER answer_rating_insert AFTER INSERT ON questions_answerlike
    REFERENCING NEW TABLE AS new_votes FOR EACH STATEMENT
    EXECUTE FUNCTION sync_post_rating('questions_answer', 'answer_id');
CREATE TRIGGER answer_rating_delete AFTER DELETE ON questions_answerlike
    REFERENCING OLD TABLE AS old_votes FOR EACH STATEMENT
    EXECUTE FUNCTION sync_post_rating('questions_answer', 'answer_id');
CREATE TRIGGER answer_rating_update AFTER UPDATE ON questions_answerlike
    REFERENCING OLD TABLE AS old_votes NEW TABLE AS new_votes FOR EACH STATEMENT
    EXECUTE FUNCTION sync_post_rating('questions_answer', 'answer_id');
CREATE TRIGGER answer_rating_truncate AFTER TRUNCATE ON questions_answerlike
    FOR EACH STATEMENT EXECUTE FUNCTION sync_post_rating('questions_answer', 'answer_id');

-- A saved model instance can carry a stale score. Only vote triggers may write it.
CREATE FUNCTION protect_post_rating() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        NEW.rating := 0;
    ELSIF pg_trigger_depth() = 1 THEN
        NEW.rating := OLD.rating;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER question_rating_protect BEFORE INSERT OR UPDATE OF rating ON questions_question
    FOR EACH ROW EXECUTE FUNCTION protect_post_rating();
CREATE TRIGGER answer_rating_protect BEFORE INSERT OR UPDATE OF rating ON questions_answer
    FOR EACH ROW EXECUTE FUNCTION protect_post_rating();
"""

REMOVE_SYNC = """
DROP TRIGGER question_rating_protect ON questions_question;
DROP TRIGGER answer_rating_protect ON questions_answer;
DROP TRIGGER question_rating_insert ON questions_questionlike;
DROP TRIGGER question_rating_update ON questions_questionlike;
DROP TRIGGER question_rating_delete ON questions_questionlike;
DROP TRIGGER question_rating_truncate ON questions_questionlike;
DROP TRIGGER answer_rating_insert ON questions_answerlike;
DROP TRIGGER answer_rating_update ON questions_answerlike;
DROP TRIGGER answer_rating_delete ON questions_answerlike;
DROP TRIGGER answer_rating_truncate ON questions_answerlike;
DROP FUNCTION protect_post_rating();
DROP FUNCTION sync_post_rating();
"""


class Migration(migrations.Migration):
    dependencies = [('questions', '0004_answer_notification')]

    operations = [
        migrations.AddField(
            model_name='question',
            name='rating',
            field=models.BigIntegerField(db_default=0, editable=False),
        ),
        migrations.AddField(
            model_name='answer',
            name='rating',
            field=models.BigIntegerField(db_default=0, editable=False),
        ),
        migrations.RunSQL(SYNC_RATINGS, REMOVE_SYNC),
        migrations.AddIndex(
            model_name='question',
            index=models.Index(fields=['-rating', '-created_at', '-id'], name='question_hot_idx'),
        ),
        migrations.RemoveIndex(model_name='answer', name='answer_question_order_idx'),
        migrations.AddIndex(
            model_name='answer',
            index=models.Index(
                fields=['question', '-is_correct', '-rating', 'created_at', 'id'],
                name='answer_question_order_idx',
            ),
        ),
        migrations.AddIndex(
            model_name='answer',
            index=models.Index(fields=['created_at'], name='answer_recent_idx'),
        ),
    ]
