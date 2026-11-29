from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import reverse

from .models import (
    Discussion,
    DiscussionReply,
    Game,
    LibraryEntry,
    LibraryReview,
)
from .templatetags.indievault_tags import (
    game_approval,
    game_gallery,
    get_user_rank,
    rank_for_count,
    steam_store_url,
)


class RankTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(
            username='rango', password='clave-rango-123'
        )

    def test_thresholds(self):
        expected = {
            0: 'Novato', 2: 'Novato',
            3: 'Explorador Indie', 7: 'Explorador Indie',
            8: 'Veterano', 15: 'Veterano',
            16: 'Cazajoyas', 29: 'Cazajoyas',
            30: 'Leyenda del Vault', 500: 'Leyenda del Vault',
        }
        for count, name in expected.items():
            with self.subTest(count=count):
                self.assertEqual(rank_for_count(count)['name'], name)

    def test_progress_and_remaining(self):
        rank = rank_for_count(5)
        self.assertEqual(rank['next_name'], 'Veterano')
        self.assertEqual(rank['remaining'], 3)
        self.assertEqual(rank['progress'], 40)  # 2 de 5 aportes dentro del tramo
        self.assertFalse(rank['is_max'])

        top = rank_for_count(30)
        self.assertTrue(top['is_max'])
        self.assertEqual(top['progress'], 100)

    def test_counts_library_reviews_threads_and_replies(self):
        games = [
            Game.objects.create(title=f'Rango {i}', studio='Estudio')
            for i in range(2)
        ]
        entries = [
            LibraryEntry.objects.create(user=self.user, game=g) for g in games
        ]
        LibraryReview.objects.create(entry=entries[0], rating=5)
        discussion = Discussion.objects.create(
            author=self.user, title='Hola', body='Cuerpo'
        )
        DiscussionReply.objects.create(
            discussion=discussion, author=self.user, body='Respuesta'
        )
        # 2 en biblioteca + 1 valoración + 1 tema + 1 comentario
        self.assertEqual(get_user_rank(self.user)['count'], 5)
        self.assertEqual(get_user_rank(self.user)['name'], 'Explorador Indie')

    def test_anonymous_user_is_novato(self):
        from django.contrib.auth.models import AnonymousUser

        self.assertEqual(get_user_rank(AnonymousUser())['name'], 'Novato')

    def test_profile_pages_show_badge_and_progress(self):
        self.client.force_login(self.user)
        for name in ('perfil', 'biblioteca'):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertContains(response, 'rank-badge rank-novato')
                self.assertContains(response, 'rank-progress-track')
                self.assertContains(response, 'Te faltan 3 aportes')

        public = self.client.get(reverse('public_profile', args=[self.user.username]))
        self.assertContains(public, 'rank-badge rank-novato')


class GameCardAndDetailTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()
        self.game = Game.objects.create(
            title='Faro Perdido', studio='Luz Azul', genres='Aventura, Puzle',
            description='Un faro, una marea y un secreto que pesa. ' * 4,
            steam_app_id=987654,
        )
        self.user = get_user_model().objects.create_user(
            username='jugador', password='clave-jugador-123'
        )

    def test_card_overlay_has_synopsis_approval_and_save_button(self):
        self.client.force_login(self.user)
        html = self.client.get(reverse('explorar_catalogo')).content.decode()
        self.assertIn('card-peek', html)
        self.assertIn('card-synopsis', html)
        self.assertIn('Sin valoraciones aún', html)
        self.assertIn('data-library-toggle', html)

    def test_approval_percentage(self):
        other = get_user_model().objects.create_user(username='otro', password='x-clave-123')
        for user, rating in ((self.user, 5), (other, 2)):
            entry = LibraryEntry.objects.create(
                user=user, game=self.game, status=LibraryEntry.Status.DONE
            )
            LibraryReview.objects.create(entry=entry, rating=rating)
        cache.clear()
        approval = game_approval(self.game)
        self.assertEqual(approval, {'pct': 50, 'count': 2})

    def test_ajax_add_and_remove_return_json(self):
        self.client.force_login(self.user)
        headers = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}

        added = self.client.post(reverse('add_to_library', args=[self.game.pk]), **headers)
        self.assertEqual(added.status_code, 200)
        self.assertEqual(added.json()['in_library'], True)
        self.assertTrue(LibraryEntry.objects.filter(user=self.user, game=self.game).exists())

        removed = self.client.post(reverse('remove_from_library', args=[self.game.pk]), **headers)
        self.assertEqual(removed.json()['in_library'], False)
        self.assertFalse(LibraryEntry.objects.filter(user=self.user, game=self.game).exists())

    def test_ajax_staff_gets_403_json(self):
        staff = get_user_model().objects.create_user(
            username='equipo', password='clave-equipo-123', is_staff=True
        )
        self.client.force_login(staff)
        response = self.client.post(
            reverse('add_to_library', args=[self.game.pk]),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(response.status_code, 403)

    def test_plain_post_still_redirects(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('add_to_library', args=[self.game.pk]))
        self.assertEqual(response.status_code, 302)

    def test_detail_sidebar_and_gallery(self):
        html = self.client.get(reverse('game_detail', args=[self.game.slug])).content.decode()
        self.assertIn('detail-side', html)
        self.assertIn('https://store.steampowered.com/app/987654/', html)
        self.assertIn('Ver en Steam', html)
        self.assertIn('data-gallery-thumb', html)
        self.assertIn('Inicia sesión para guardar', html)
        self.assertIn(f'{reverse("explorar_catalogo")}?genre=Aventura', html)

    def test_detail_save_button_for_player(self):
        self.client.force_login(self.user)
        html = self.client.get(reverse('game_detail', args=[self.game.slug])).content.decode()
        self.assertIn('Guardar en Biblioteca', html)

    def test_helpers_without_steam_id(self):
        game = Game.objects.create(title='Sin Steam', studio='X')
        self.assertEqual(steam_store_url(game), '')
        self.assertEqual(game_gallery(game), [])

    def test_similar_games_prefer_shared_genres(self):
        both = Game.objects.create(title='Gemelo', studio='A', genres='Aventura, Puzle')
        one = Game.objects.create(title='Primo', studio='B', genres='Aventura')
        Game.objects.create(title='Ajeno', studio='C', genres='Carreras')
        response = self.client.get(reverse('game_detail', args=[self.game.slug]))
        related = list(response.context['related'])
        # Con dos géneros en común, "Gemelo" va primero; el resto comparte al menos uno.
        self.assertEqual(related[0], both)
        self.assertNotIn(self.game, related)
        self.assertLessEqual(len(related), 4)
        self.assertFalse(any(g.title == 'Ajeno' for g in related))
        self.assertTrue(all(
            {'aventura', 'puzle'} & {x.lower() for x in g.genre_list()}
            for g in related
        ))
        self.assertIsNotNone(one.pk)

    def test_review_author_shows_rank_badge(self):
        entry = LibraryEntry.objects.create(
            user=self.user, game=self.game, status=LibraryEntry.Status.DONE
        )
        LibraryReview.objects.create(entry=entry, rating=4, review='Muy bueno')
        html = self.client.get(reverse('game_detail', args=[self.game.slug])).content.decode()
        self.assertIn('rank-badge', html)
