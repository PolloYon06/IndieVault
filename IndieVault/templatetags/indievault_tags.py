import hashlib
import os
import re

from django import template
from django.contrib.staticfiles import finders
from django.core.cache import cache
from django.db import DatabaseError, transaction
from django.db.models import Count, Q
from django.templatetags.static import static as static_url
from django.urls import reverse

register = template.Library()

# Steam publica las mismas imágenes que usa su tienda en un CDN abierto. No
# descargamos nada: el navegador las pide directamente y, si un juego no tiene
# arte, la plantilla cae a una portada generada.
STEAM_CDN = 'https://cdn.cloudflare.steamstatic.com/steam/apps/{app_id}/{asset}.jpg'

# Alias legibles para las plantillas: el tamaño vertical es el que mejor encaja
# en las tarjetas del catálogo y el horizontal en la cabecera de la ficha.
STEAM_ASSETS = {
    'portrait': 'library_600x900',
    'header': 'header',
    'capsule': 'capsule_616x353',
}


@register.filter
def steam_cover(game, asset='portrait'):
    """URL de la portada en el CDN de Steam, o cadena vacía si no hay app id."""
    app_id = getattr(game, 'steam_app_id', None)
    if not app_id:
        return ''
    return STEAM_CDN.format(app_id=app_id, asset=STEAM_ASSETS.get(asset, asset))


@register.filter
def cover_tint(game):
    """Degradado estable para la portada de respaldo.

    Respeta el color que haya elegido el equipo en el panel y, si no hay,
    deriva un tono del título para que cada juego tenga una portada distinta
    sin guardar nada en la base de datos.
    """
    tint = (getattr(game, 'tint', '') or '').strip()
    if tint:
        return tint

    title = (getattr(game, 'title', '') or '').strip() or 'IndieVault'
    digest = hashlib.sha1(title.encode('utf-8')).hexdigest()
    hue = int(digest[:4], 16) % 360
    return (
        f'linear-gradient(150deg, hsl({hue} 42% 26%) 0%, '
        f'hsl({(hue + 42) % 360} 48% 15%) 58%, #0b0b13 100%)'
    )


@register.filter
def cover_initials(game):
    """Dos iniciales para la portada de respaldo."""
    title = (getattr(game, 'title', '') or '').strip()
    if not title:
        return 'IV'

    words = [word for word in re.split(r'[\s:·–—-]+', title) if word]
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


@register.filter
def display_name(user):
    """Nombre completo si existe; si no, el usuario."""
    if not user:
        return ''
    return user.get_full_name().strip() or user.username


@register.filter
def initials(user):
    """Dos iniciales para el avatar de respaldo."""
    if not user:
        return '?'

    full_name = user.get_full_name().strip()
    if full_name:
        parts = full_name.split()
        return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else '')).upper()

    return user.username[:2].upper()


@register.filter
def avatar_url(user):
    """URL del avatar o cadena vacía si la cuenta no tiene uno.

    Prioriza la foto guardada en la base; si es una cuenta antigua, cae al
    archivo que todavía esté en media/.
    """
    profile = getattr(user, 'profile', None)
    if profile is None:
        return ''

    if profile.avatar_data:
        url = reverse('profile_avatar', args=[profile.user_id])
        version = profile.avatar_version
        return f'{url}?v={version}' if version else url

    if not profile.avatar:
        return ''

    try:
        return profile.avatar.url
    except ValueError:
        return ''


@register.simple_tag
def static_v(path):
    """URL de un estático con su fecha de modificación como versión.

    Nginx cachea /static durante una semana, así que al cambiar un archivo
    cambia el parámetro y los navegadores piden la versión nueva.
    """
    url = static_url(path)
    absolute = finders.find(path)
    if absolute:
        try:
            return f'{url}?v={int(os.path.getmtime(absolute))}'
        except OSError:
            pass
    return url


# ---------------------------------------------------------------------------
# Ficha y tarjetas de juego
# ---------------------------------------------------------------------------

STEAM_STORE_URL = 'https://store.steampowered.com/app/{app_id}/'

# Artes horizontales/verticales que Steam publica para cualquier app id. No
# guardamos capturas en la base, así que la galería usa estos recursos.
GALLERY_ASSETS = (
    ('header', 'Cabecera'),
    ('library_hero', 'Arte principal'),
    ('capsule_616x353', 'Cápsula'),
    ('library_600x900', 'Portada vertical'),
)

APPROVAL_CACHE_KEY = 'iv:game-approval'
APPROVAL_CACHE_SECONDS = 60
# Una nota de 4 o 5 estrellas cuenta como recomendación.
APPROVAL_MIN_RATING = 4


@register.filter
def steam_store_url(game):
    """Enlace a la tienda de Steam del juego, o cadena vacía sin app id."""
    app_id = getattr(game, 'steam_app_id', None)
    if not app_id:
        return ''
    return STEAM_STORE_URL.format(app_id=app_id)


@register.filter
def game_gallery(game):
    """Lista de imágenes {url, label} para la galería de la ficha."""
    app_id = getattr(game, 'steam_app_id', None)
    if not app_id:
        return []
    return [
        {'url': STEAM_CDN.format(app_id=app_id, asset=asset), 'label': label}
        for asset, label in GALLERY_ASSETS
    ]


def _approval_table():
    """Aprobación por juego en una sola consulta agrupada (cacheada 60 s)."""
    from IndieVault.models import LibraryReview

    def build():
        try:
            with transaction.atomic():
                rows = (
                    LibraryReview.objects.values('entry__game_id')
                    .annotate(
                        total=Count('pk'),
                        liked=Count('pk', filter=Q(rating__gte=APPROVAL_MIN_RATING)),
                    )
                )
                return {
                    row['entry__game_id']: (row['liked'], row['total'])
                    for row in rows
                }
        except DatabaseError:
            return {}

    return cache.get_or_set(APPROVAL_CACHE_KEY, build, APPROVAL_CACHE_SECONDS)


@register.filter
def game_approval(game):
    """Porcentaje de recomendación de la comunidad: {'pct', 'count'} o None."""
    liked, total = _approval_table().get(getattr(game, 'pk', None), (0, 0))
    if not total:
        return None
    return {'pct': round(liked * 100 / total), 'count': total}


# ---------------------------------------------------------------------------
# Rangos comunitarios
# ---------------------------------------------------------------------------

# (aportes mínimos, clave CSS, apodo). Se calculan al vuelo: no hay columnas.
RANKS = (
    (0, 'novato', 'Novato'),
    (3, 'explorador', 'Explorador Indie'),
    (8, 'veterano', 'Veterano'),
    (16, 'cazajoyas', 'Cazajoyas'),
    (30, 'leyenda', 'Leyenda del Vault'),
)
RANK_CACHE_SECONDS = 30


def _safe_count(queryset):
    try:
        with transaction.atomic():
            return queryset.count()
    except DatabaseError:
        return 0


def _count_contributions(user):
    """Juegos en biblioteca + reseñas + temas + comentarios de la persona."""
    from IndieVault.models import (
        Discussion,
        DiscussionReply,
        LibraryEntry,
        LibraryReview,
    )

    return (
        _safe_count(LibraryEntry.objects.filter(user=user))
        + _safe_count(LibraryReview.objects.filter(entry__user=user))
        + _safe_count(Discussion.objects.filter(author=user))
        + _safe_count(DiscussionReply.objects.filter(author=user))
    )


def rank_for_count(count):
    """Describe el rango que corresponde a un total de aportes."""
    index = 0
    for position, (minimum, _slug, _name) in enumerate(RANKS):
        if count >= minimum:
            index = position
    minimum, slug, name = RANKS[index]
    is_max = index == len(RANKS) - 1

    if is_max:
        next_name, next_at, remaining, progress = '', None, 0, 100
    else:
        next_at, _next_slug, next_name = RANKS[index + 1]
        remaining = next_at - count
        span = next_at - minimum
        progress = int((count - minimum) * 100 / span)

    return {
        'name': name,
        'slug': slug,
        'count': count,
        'is_max': is_max,
        'next_name': next_name,
        'next_at': next_at,
        'remaining': remaining,
        'progress': progress,
    }


@register.filter
def get_user_rank(user):
    """Apodo comunitario de una persona según su participación total."""
    if not user or getattr(user, 'pk', None) is None:
        return rank_for_count(0)

    key = f'iv:rank:{user.pk}'
    count = cache.get(key)
    if count is None:
        count = _count_contributions(user)
        cache.set(key, count, RANK_CACHE_SECONDS)
    return rank_for_count(count)


@register.inclusion_tag('partials/_rank_badge.html')
def rank_badge(user):
    """Insignia con el apodo, para ir junto al nombre de usuario."""
    return {'rank': get_user_rank(user)}


@register.inclusion_tag('partials/_rank_progress.html')
def rank_progress(user):
    """Barra con los aportes que faltan para el siguiente apodo."""
    return {'rank': get_user_rank(user)}
