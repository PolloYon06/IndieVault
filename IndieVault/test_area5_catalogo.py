from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import DatabaseError
from django.test import TestCase
from django.urls import reverse

from .catalog_helpers import (
    CATALOG_EXTRA_SORTS,
    CATALOG_EXTRA_SORT_VALUES,
    CATALOG_RATED_LABEL,
    filter_and_sort_catalog,
)
from .models import Game, LibraryEntry, LibraryReview

User = get_user_model()


class FilterAndSortCatalogTests(TestCase):
    def setUp(self):
        self.user1 = User.objects.create_user(username='player1', password='secret')
        self.user2 = User.objects.create_user(username='player2', password='secret')
        self.user3 = User.objects.create_user(username='player3', password='secret')

        self.game_a = Game.objects.create(title='Alpha', studio='Studio A', genres='RPG', price=10)
        self.game_b = Game.objects.create(title='Beta', studio='Studio B', genres='RPG', price=15)
        self.game_c = Game.objects.create(title='Gamma', studio='Studio C', genres='Acción', price=0)

        # Guardados: game_b tiene 3, game_a tiene 2, game_c tiene 0
        LibraryEntry.objects.create(user=self.user1, game=self.game_a)
        LibraryEntry.objects.create(user=self.user2, game=self.game_a)

        entry_b1 = LibraryEntry.objects.create(user=self.user1, game=self.game_b)
        entry_b2 = LibraryEntry.objects.create(user=self.user2, game=self.game_b)
        LibraryEntry.objects.create(user=self.user3, game=self.game_b)

        # Valoraciones:
        # game_a: 1 valoración de 5★ (avg 5.0, count 1)
        # game_b: 2 valoraciones de 5★ y 3★ (avg 4.0, count 2)
        # game_c: sin valoraciones
        entry_a1 = LibraryEntry.objects.get(user=self.user1, game=self.game_a)
        LibraryReview.objects.create(entry=entry_a1, rating=5, review='Excelente')
        LibraryReview.objects.create(entry=entry_b1, rating=5, review='Muy bueno')
        LibraryReview.objects.create(entry=entry_b2, rating=3, review='Entretenido')

    def test_constants_in_spanish(self):
        self.assertEqual(
            dict(CATALOG_EXTRA_SORTS),
            {'popular': 'Más guardados', 'top_rated': 'Mejor valorados'},
        )
        self.assertEqual(CATALOG_EXTRA_SORT_VALUES, {'popular', 'top_rated'})
        self.assertEqual(CATALOG_RATED_LABEL, 'Solo con valoraciones')

    def test_sort_popular_orders_by_saves_count_desc(self):
        base_qs = Game.objects.filter(pk__in=[self.game_a.pk, self.game_b.pk, self.game_c.pk])
        qs, sort, rated_only = filter_and_sort_catalog(base_qs, 'popular', False)
        self.assertEqual(sort, 'popular')
        self.assertFalse(rated_only)
        self.assertEqual(list(qs), [self.game_b, self.game_a, self.game_c])

    def test_sort_top_rated_orders_by_avg_rating_then_reviews_count(self):
        # Añadir otro juego con promedio 4.0 pero solo 1 reseña para verificar desempate por reviews_count
        game_d = Game.objects.create(title='Delta', studio='Studio D', genres='Puzzle', price=5)
        entry_d1 = LibraryEntry.objects.create(user=self.user1, game=game_d)
        LibraryReview.objects.create(entry=entry_d1, rating=4, review='Bueno')

        base_qs = Game.objects.filter(
            pk__in=[self.game_a.pk, self.game_b.pk, self.game_c.pk, game_d.pk]
        )
        qs, sort, rated_only = filter_and_sort_catalog(base_qs, 'top_rated', False)
        self.assertEqual(sort, 'top_rated')
        self.assertFalse(rated_only)
        # Orden esperado: game_a (5.0, 1), game_b (4.0, 2), game_d (4.0, 1), game_c (0.0, 0)
        self.assertEqual(list(qs), [self.game_a, self.game_b, game_d, self.game_c])

    def test_rated_only_filters_games_with_reviews(self):
        qs, sort, rated_only = filter_and_sort_catalog(Game.objects.all(), '', True)
        self.assertEqual(sort, '')
        self.assertTrue(rated_only)
        self.assertEqual(set(qs), {self.game_a, self.game_b})

        qs_str, _, rated_only_str = filter_and_sort_catalog(Game.objects.all(), '', '1')
        self.assertTrue(rated_only_str)
        self.assertEqual(set(qs_str), {self.game_a, self.game_b})

    def test_rated_only_and_popular_combined(self):
        qs, sort, rated_only = filter_and_sort_catalog(Game.objects.all(), 'popular', '1')
        self.assertEqual(sort, 'popular')
        self.assertTrue(rated_only)
        self.assertEqual(list(qs), [self.game_b, self.game_a])

    def test_database_error_fallback(self):
        with patch('IndieVault.catalog_helpers.LibraryReview.objects.exists', side_effect=DatabaseError('no table')):
            qs, sort, rated_only = filter_and_sort_catalog(Game.objects.all(), 'top_rated', True)
            self.assertEqual(sort, 'top_rated')
            self.assertFalse(rated_only)
            self.assertEqual(list(qs), list(Game.objects.order_by('pk')))

    def test_catalog_template_renders_new_sort_and_rated_options(self):
        response = self.client.get(reverse('explorar_catalogo'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="popular"')
        self.assertContains(response, 'Más guardados')
        self.assertContains(response, 'value="top_rated"')
        self.assertContains(response, 'Mejor valorados')
        self.assertContains(response, 'name="rated"')
        self.assertContains(response, 'Solo con valoraciones')

    def test_catalog_http_popular_top_rated_and_rated_filter(self):
        resp_popular = self.client.get(reverse('explorar_catalogo'), {'sort': 'popular'})
        self.assertEqual(resp_popular.status_code, 200)
        popular_titles = [g.title for g in resp_popular.context['games']]
        self.assertEqual(popular_titles[0], 'Beta')

        resp_top = self.client.get(
            reverse('explorar_catalogo'), {'sort': 'top_rated', 'rated': '1'}
        )
        self.assertEqual(resp_top.status_code, 200)
        top_titles = [g.title for g in resp_top.context['games']]
        self.assertEqual(top_titles, ['Alpha', 'Beta'])
        self.assertNotIn('Gamma', top_titles)
