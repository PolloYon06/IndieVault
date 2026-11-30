from django.db import DatabaseError, transaction
from django.db.models import Avg, Count, Exists, FloatField, OuterRef, Value
from django.db.models.functions import Coalesce

from .models import LibraryReview

CATALOG_EXTRA_SORTS = (
    ('popular', 'Más guardados'),
    ('top_rated', 'Mejor valorados'),
)
CATALOG_EXTRA_SORT_VALUES = {value for value, _ in CATALOG_EXTRA_SORTS}
CATALOG_RATED_LABEL = 'Solo con valoraciones'


def _library_review_available():
    """Comprueba de forma segura si la tabla de LibraryReview está disponible."""
    try:
        with transaction.atomic():
            LibraryReview.objects.exists()
        return True
    except DatabaseError:
        return False


def filter_and_sort_catalog(games_qs, sort, rated_only):
    """Aplica filtro de juegos valorados y ordenamientos comunitarios al catálogo.

    Acepta `rated_only` como booleano o cadena ('1', 'true', 'on') y devuelve
    `(games_qs, sort, rated_only)` con `rated_only` normalizado a booleano.
    """
    is_rated_only = rated_only in (True, '1', 'true', 'on')

    if is_rated_only:
        if _library_review_available():
            games_qs = games_qs.filter(
                Exists(LibraryReview.objects.filter(entry__game_id=OuterRef('pk')))
            )
        else:
            is_rated_only = False

    if sort == 'popular':
        games_qs = games_qs.annotate(
            saves_count=Count('library_entries', distinct=True),
        ).order_by('-saves_count', 'pk')
    elif sort == 'top_rated':
        if _library_review_available():
            games_qs = games_qs.annotate(
                avg_rating=Coalesce(
                    Avg('library_entries__review_record__rating'),
                    Value(0.0),
                    output_field=FloatField(),
                ),
                reviews_count=Count('library_entries__review_record', distinct=True),
            ).order_by('-avg_rating', '-reviews_count', 'pk')
        else:
            games_qs = games_qs.order_by('pk')

    return games_qs, sort, is_rated_only
