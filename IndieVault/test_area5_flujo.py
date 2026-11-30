from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .models import Game, LibraryEntry, LibraryReview

User = get_user_model()


class Area1BibliotecaYFlujoRapidoTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username='jugador1', password='Password123!')
        self.game = Game.objects.create(
            title='Hollow Echo',
            slug='hollow-echo',
            studio='Studio Norte',
            year=2025,
            genres='Metroidvania, Acción',
            price='14.99',
        )

    def test_update_library_status_respects_safe_next_and_rejects_external(self):
        entry = LibraryEntry.objects.create(
            user=self.user,
            game=self.game,
            status=LibraryEntry.Status.WANT,
        )
        self.client.force_login(self.user)
        detail_url = reverse('game_detail', args=[self.game.slug])

        resp = self.client.post(
            reverse('update_library_status', args=[entry.pk]),
            {'status': LibraryEntry.Status.DONE, 'next': detail_url},
        )
        self.assertRedirects(resp, detail_url, fetch_redirect_response=False)
        entry.refresh_from_db()
        self.assertEqual(entry.status, LibraryEntry.Status.DONE)

        # External next must be rejected and fall back to biblioteca
        resp_ext = self.client.post(
            reverse('update_library_status', args=[entry.pk]),
            {'status': LibraryEntry.Status.PLAYING, 'next': 'https://evil.example/phish'},
        )
        self.assertRedirects(resp_ext, reverse('biblioteca'), fetch_redirect_response=False)
        entry.refresh_from_db()
        self.assertEqual(entry.status, LibraryEntry.Status.PLAYING)

    def test_game_detail_shows_status_selector_studio_link_and_rate_shortcut(self):
        entry = LibraryEntry.objects.create(
            user=self.user,
            game=self.game,
            status=LibraryEntry.Status.PLAYING,
        )
        self.client.force_login(self.user)
        detail_url = reverse('game_detail', args=[self.game.slug])

        resp = self.client.get(detail_url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, reverse('update_library_status', args=[entry.pk]))
        self.assertContains(resp, f'name="next" value="{detail_url}"')
        self.assertContains(resp, f"{reverse('explorar_catalogo')}?q=Studio%20Norte")
        self.assertNotContains(resp, 'Valorar ahora')

        entry.status = LibraryEntry.Status.DONE
        entry.save(update_fields=['status'])
        resp_done = self.client.get(detail_url)
        self.assertEqual(resp_done.status_code, 200)
        self.assertContains(resp_done, 'href="#ratings-title"')
        self.assertContains(resp_done, 'Valorar ahora')

    def test_biblioteca_query_count_is_constant_without_n_plus_one(self):
        self.client.force_login(self.user)

        # Seed 1 finished game with a review
        entry1 = LibraryEntry.objects.create(
            user=self.user,
            game=self.game,
            status=LibraryEntry.Status.DONE,
        )
        LibraryReview.objects.create(
            entry=entry1,
            rating=5,
            review='Excelente ritmo y combate.',
        )

        # Warm up cache (e.g., rank cache) and measure baseline queries
        self.client.get(reverse('biblioteca'))
        with CaptureQueriesContext(connection) as ctx_one:
            resp_one = self.client.get(reverse('biblioteca'))
        self.assertEqual(resp_one.status_code, 200)
        self.assertContains(resp_one, 'Excelente ritmo y combate.')

        # Add 6 more games across all statuses, with 4 more reviews
        statuses = [
            LibraryEntry.Status.WANT,
            LibraryEntry.Status.PLAYING,
            LibraryEntry.Status.DONE,
            LibraryEntry.Status.DONE,
            LibraryEntry.Status.DONE,
            LibraryEntry.Status.DONE,
        ]
        for idx, st in enumerate(statuses, start=2):
            g = Game.objects.create(
                title=f'Indie Game {idx}',
                slug=f'indie-game-{idx}',
                studio=f'Studio {idx}',
                year=2024,
                genres='Indie',
                price='9.99',
            )
            e = LibraryEntry.objects.create(user=self.user, game=g, status=st)
            if st == LibraryEntry.Status.DONE:
                LibraryReview.objects.create(
                    entry=e,
                    rating=4,
                    review=f'Reseña del juego {idx}.',
                )

        # Query count must remain identical regardless of library size
        with self.assertNumQueries(len(ctx_one)):
            resp_many = self.client.get(reverse('biblioteca'))
        self.assertEqual(resp_many.status_code, 200)
        self.assertLessEqual(len(ctx_one), 12)
        self.assertContains(resp_many, 'Reseña del juego 6.')
        self.assertContains(resp_many, 'Indie Game 2')
