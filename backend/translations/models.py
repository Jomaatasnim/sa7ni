from django.db import models


class Translation(models.Model):
    """Cache of provider results keyed on (sha256(source text), source lang, target lang)."""

    source_hash = models.CharField(max_length=64)
    source_lang = models.CharField(max_length=8)
    target_lang = models.CharField(max_length=8)
    source_text = models.TextField()
    translated_text = models.TextField()
    provider = models.CharField(max_length=20)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["source_hash", "source_lang", "target_lang"],
                                               name="translation_unique_key")]
