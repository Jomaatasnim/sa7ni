"""pg_trgm GIN index on Recipe.search_document (PostgreSQL only; skipped on SQLite dev/test DBs).

`search_document` is stored lower-cased, so `search_document LIKE '%term%'` (Django `__contains`)
and `%>` word similarity are both served by this index.
"""

from django.db import migrations


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    schema_editor.execute(
        "CREATE INDEX IF NOT EXISTS recipe_search_trgm_idx "
        "ON recipes_recipe USING gin (search_document gin_trgm_ops)"
    )


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute("DROP INDEX IF EXISTS recipe_search_trgm_idx")


class Migration(migrations.Migration):
    dependencies = [("recipes", "0001_initial")]
    operations = [migrations.RunPython(forwards, backwards)]
