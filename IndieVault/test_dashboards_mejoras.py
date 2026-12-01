from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import (
    Discussion,
    Enterprise,
    Game,
    LibraryEntry,
    LibraryReview,
)
from .panel_views import PANEL_METRICS_CACHE_PREFIX
from .templatetags.indievault_tags import game_approval


class EnterpriseDashboardEnhancementsTests(TestCase):
    def setUp(self):
        cache.clear()
        User = get_user_model()
        self.studio_user = User.objects.create_user(
            username='estudio_metrics', password='clave-estudio-123'
        )
        self.enterprise = Enterprise.objects.create(
            user=self.studio_user,
            studio_name='Estudio Bruma',
            is_verified=True,
        )
        self.other_user = User.objects.create_user(
            username='otro_estudio', password='clave-estudio-123'
        )
        self.other_enterprise = Enterprise.objects.create(
            user=self.other_user,
            studio_name='Estudio Ajeno',
            is_verified=True,
        )
        self.player_a = User.objects.create_user(
            username='jugadora_a', password='clave-jugador-123'
        )
        self.player_b = User.objects.create_user(
            username='jugador_b', password='clave-jugador-123'
        )

        self.game = Game.objects.create(
            title='Isla Bruma',
            studio='Estudio Bruma',
            genres='Aventura, Puzle',
            description='Aventura breve.',
            publisher=self.enterprise,
        )
        self.other_game = Game.objects.create(
            title='Juego Externo',
            studio='Estudio Ajeno',
            genres='Acción',
            description='Otro título.',
            publisher=self.other_enterprise,
        )

        entry_a = LibraryEntry.objects.create(
            user=self.player_a, game=self.game, status=LibraryEntry.Status.DONE
        )
        LibraryEntry.objects.create(
            user=self.player_b, game=self.game, status=LibraryEntry.Status.WANT
        )
        LibraryReview.objects.create(entry=entry_a, rating=5, review='Excelente')

        other_entry = LibraryEntry.objects.create(
            user=self.player_a, game=self.other_game, status=LibraryEntry.Status.DONE
        )
        LibraryReview.objects.create(entry=other_entry, rating=1, review='Malo')

        Discussion.objects.create(
            author=self.player_a,
            game=self.game,
            title='Guía inicial',
            body='¿Algún consejo?',
        )

    def tearDown(self):
        cache.clear()

    def test_enterprise_dashboard_shows_ratings_approval_actions_and_chart(self):
        self.client.force_login(self.studio_user)
        response = self.client.get(reverse('enterprise_dashboard'))
        self.assertEqual(response.status_code, 200)

        self.assertContains(response, '2 en biblioteca · 0 en curso · 1 terminado · 1 pendiente')
        self.assertContains(response, '★ 5,0 (1)')
        self.assertContains(response, '100% recomienda')
        self.assertContains(response, '1 hilo')
        self.assertContains(response, reverse('enterprise_game_edit', args=[self.game.id]))
        self.assertContains(response, reverse('game_detail', args=[self.game.slug]))
        self.assertContains(response, reverse('game_community', args=[self.game.slug]))
        self.assertContains(response, 'chart-specs')
        self.assertContains(response, 'Tracción por juego publicado')
        # La reseña de 1 estrella en el otro estudio no debe afectar al estudio actual.
        self.assertNotContains(response, '50% recomienda')


class AdminDashboardEnhancementsTests(TestCase):
    def setUp(self):
        cache.clear()
        User = get_user_model()
        self.staff = User.objects.create_user(
            username='staff_metrics', password='clave-staff-123', is_staff=True
        )
        self.player = User.objects.create_user(
            username='player_metrics', password='clave-player-123'
        )
        self.complete_game = Game.objects.create(
            title='Ficha Completa',
            studio='Estudio Ok',
            genres='Aventura',
            description='Descripción completa.',
        )
        self.incomplete_game = Game.objects.create(
            title='Ficha Incompleta',
            studio='Estudio Pendiente',
            genres='',
            description='',
        )
        entry = LibraryEntry.objects.create(
            user=self.player,
            game=self.complete_game,
            status=LibraryEntry.Status.DONE,
        )
        self.review = LibraryReview.objects.create(entry=entry, rating=5)

    def tearDown(self):
        cache.clear()

    def test_health_alert_links_to_filtered_panel_games(self):
        self.client.force_login(self.staff)
        dashboard = self.client.get(reverse('panel_dashboard'))
        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, f'{reverse("panel_games")}?health=incomplete')

        filtered = self.client.get(reverse('panel_games'), {'health': 'incomplete'})
        self.assertEqual(filtered.status_code, 200)
        self.assertContains(filtered, 'Ficha Incompleta')
        self.assertNotContains(filtered, 'Ficha Completa')

    def test_panel_dashboard_includes_reviews_and_respects_range_and_cache(self):
        old_dt = timezone.now() - timedelta(days=20)
        LibraryReview.objects.filter(pk=self.review.pk).update(updated_at=old_dt)

        self.client.force_login(self.staff)
        resp_7d = self.client.get(reverse('panel_dashboard'), {'range': '7d'})
        self.assertEqual(resp_7d.context['total_reviews'], 1)
        self.assertEqual(resp_7d.context['period_reviews'], 0)
        self.assertEqual(resp_7d.context['approval_pct'], 100)
        self.assertContains(resp_7d, '+0 en 7 días · 100% aprueba')

        self.assertIsNotNone(cache.get(f'{PANEL_METRICS_CACHE_PREFIX}7d'))

        # Crear un juego desde el panel debe invalidar la caché de métricas.
        create_resp = self.client.post(reverse('panel_game_create'), {
            'title': 'Nuevo Desde Panel',
            'studio': 'Estudio Nuevo',
            'genres': 'Rol',
            'description': 'Con ficha completa.',
            'year': 2026,
            'price': '0.00',
            'symbol': '★',
            'tint': '',
        })
        self.assertRedirects(create_resp, reverse('panel_games'))
        self.assertIsNone(cache.get(f'{PANEL_METRICS_CACHE_PREFIX}7d'))

    def test_admin_charts_include_maintainer_navigation_links(self):
        self.client.force_login(self.staff)
        dashboard = self.client.get(reverse('panel_dashboard'))
        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, 'Ver juegos ↗')
        self.assertContains(dashboard, 'Ver usuarios ↗')
        self.assertContains(dashboard, 'Ver empresas ↗')
        self.assertContains(
            dashboard, f'{reverse("panel_games")}?q=Estudio%20Ok'
        )

        stats_resp = self.client.get(reverse('panel_stats'))
        self.assertEqual(stats_resp.status_code, 200)
        self.assertContains(stats_resp, 'Ver biblioteca ↗')
        charts = {c['id']: c for c in stats_resp.context['charts']}
        self.assertEqual(
            charts['admin-genres']['levels']['Aventura']['action_url'],
            f'{reverse("panel_games")}?q=Aventura',
        )
        self.assertEqual(
            charts['admin-price']['levels']['Gratis']['action_url'],
            f'{reverse("panel_games")}?price=free',
        )


class PlayerDashboardEnhancementsTests(TestCase):
    def setUp(self):
        cache.clear()
        User = get_user_model()
        self.player = User.objects.create_user(
            username='jugadora_stats', password='clave-player-123'
        )
        self.done_rated = Game.objects.create(
            title='Terminado Valorado', studio='S1', genres='Aventura'
        )
        self.done_unrated = Game.objects.create(
            title='Terminado Pendiente Nota', studio='S2', genres='Puzle'
        )
        self.playing_game = Game.objects.create(
            title='En Curso Actual', studio='S3', genres='Rol'
        )
        rated_entry = LibraryEntry.objects.create(
            user=self.player,
            game=self.done_rated,
            status=LibraryEntry.Status.DONE,
        )
        LibraryReview.objects.create(entry=rated_entry, rating=4)
        self.unrated_entry = LibraryEntry.objects.create(
            user=self.player,
            game=self.done_unrated,
            status=LibraryEntry.Status.DONE,
        )
        self.playing_entry = LibraryEntry.objects.create(
            user=self.player,
            game=self.playing_game,
            status=LibraryEntry.Status.PLAYING,
        )

    def tearDown(self):
        cache.clear()

    def test_estadisticas_shows_rank_completion_distribution_and_quick_rate(self):
        Discussion.objects.create(
            author=self.player,
            game=self.done_rated,
            title='Opinión sobre el final',
            body='Gran cierre.',
            category=Discussion.Category.HELP,
        )

        self.client.force_login(self.player)
        response = self.client.get(reverse('estadisticas'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'kpi-grid')
        self.assertContains(response, 'En mi biblioteca')
        self.assertContains(response, 'rank-progress-track')
        self.assertContains(response, 'Tasa de finalización')
        self.assertContains(response, '67%')
        self.assertContains(response, 'Distribución de estrellas')
        self.assertContains(response, 'Actividad en comunidad')
        self.assertContains(response, 'user-ratings')
        self.assertContains(response, 'user-community')
        self.assertContains(response, 'Terminados sin valorar')
        self.assertContains(response, 'Terminado Pendiente Nota')
        self.assertContains(
            response, reverse('rate_library_entry', args=[self.unrated_entry.id])
        )
        self.assertNotContains(
            response, reverse('rate_library_entry', args=[self.playing_entry.id])
        )

        chart_ids = {chart['id']: chart for chart in response.context['charts']}
        self.assertIn('4 ★', chart_ids['user-ratings']['levels'])
        self.assertIn(Discussion.Category.HELP.label, chart_ids['user-community']['levels'])

        # Precargar caché de aprobación para confirmar que se invalida al calificar.
        self.assertIsNone(game_approval(self.done_unrated))

        # Puntuar desde /estadisticas/ redirige de vuelta y actualiza gráficos + aprobación.
        rate_resp = self.client.post(
            reverse('rate_library_entry', args=[self.unrated_entry.id]),
            {'rating': '5', 'next': reverse('estadisticas')},
        )
        self.assertRedirects(rate_resp, reverse('estadisticas'))
        self.assertEqual(game_approval(self.done_unrated), {'pct': 100, 'count': 1})

        refreshed = self.client.get(reverse('estadisticas'))
        self.assertContains(refreshed, '¡Al día! Ya valoraste todos tus juegos terminados.')
        self.assertContains(refreshed, '★ 4,5')
        refreshed_charts = {chart['id']: chart for chart in refreshed.context['charts']}
        self.assertEqual(refreshed_charts['user-ratings']['values'], [1, 1, 0, 0, 0])
