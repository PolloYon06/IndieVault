/*
 * Guardar / quitar de la biblioteca sin recargar la página.
 *
 * Mejora progresiva: los formularios `form[data-library-toggle]` funcionan sin
 * JavaScript (POST normal y redirección). Aquí los interceptamos, enviamos el
 * mismo formulario con fetch (lleva su token CSRF) y actualizamos todos los
 * botones de ese juego que haya en la página.
 */
(function () {
    'use strict';

    const LABELS = {
        corner: {
            out: { text: '+', title: 'Añadir a biblioteca', aria: 'Añadir a biblioteca: ' },
            in: { text: '✓', title: 'Quitar de la biblioteca', aria: 'Quitar de la biblioteca: ' },
        },
        peek: {
            out: { text: '+ Guardar', aria: 'Añadir a biblioteca: ' },
            in: { text: '✓ Guardado · Quitar', aria: 'Quitar de la biblioteca: ' },
        },
        side: {
            out: { text: 'Guardar en Biblioteca' },
            in: { text: 'Quitar de la biblioteca' },
        },
    };

    const swapUrl = (url) => (
        url.includes('/agregar/')
            ? url.replace('/agregar/', '/quitar/')
            : url.replace('/quitar/', '/agregar/')
    );

    function toastStack() {
        let stack = document.getElementById('toast-stack');
        if (!stack) {
            stack = document.createElement('div');
            stack.id = 'toast-stack';
            stack.className = 'toast-stack';
            stack.setAttribute('role', 'status');
            stack.setAttribute('aria-live', 'polite');
            document.body.appendChild(stack);
        }
        return stack;
    }

    function showToast(message, kind) {
        const toast = document.createElement('p');
        toast.className = 'toast' + (kind ? ' toast-' + kind : '');
        toast.textContent = message;
        toastStack().appendChild(toast);
        requestAnimationFrame(() => toast.classList.add('is-visible'));
        setTimeout(() => {
            toast.classList.remove('is-visible');
            setTimeout(() => toast.remove(), 260);
        }, 3200);
    }

    function applyState(form, saved) {
        const variant = form.dataset.variant;
        const set = (LABELS[variant] || LABELS.side)[saved ? 'in' : 'out'];
        const button = form.querySelector('button');
        const title = form.dataset.title || '';

        form.dataset.state = saved ? 'in' : 'out';
        form.action = swapUrl(form.getAttribute('action'));
        button.textContent = set.text;
        button.classList.toggle('in-library', saved);
        if (variant === 'side') {
            button.classList.toggle('remove', saved);
            button.classList.toggle('add', !saved);
        }
        if (set.title) button.title = set.title;
        else button.removeAttribute('title');
        if (set.aria) button.setAttribute('aria-label', set.aria + title);
    }

    async function onSubmit(event) {
        const form = event.target.closest('form[data-library-toggle]');
        if (!form) return;
        event.preventDefault();

        const button = form.querySelector('button');
        if (button.disabled) return;
        button.disabled = true;
        form.classList.add('is-busy');

        try {
            const response = await fetch(form.action, {
                method: 'POST',
                body: new FormData(form),
                credentials: 'same-origin',
                headers: {
                    'X-Requested-With': 'XMLHttpRequest',
                    'Accept': 'application/json',
                },
            });

            // Sesión caducada: el servidor redirige al login.
            if (response.redirected) {
                window.location.href = response.url;
                return;
            }

            const data = await response.json();
            if (!response.ok || !data.ok) {
                showToast(data.message || 'No se pudo actualizar tu biblioteca.', 'error');
                return;
            }

            document
                .querySelectorAll('form[data-library-toggle][data-game-id="' + data.game_id + '"]')
                .forEach((other) => applyState(other, data.in_library));
            showToast(data.message, data.in_library ? 'ok' : '');
        } catch (error) {
            showToast('Sin conexión. Inténtalo de nuevo.', 'error');
        } finally {
            button.disabled = false;
            form.classList.remove('is-busy');
        }
    }

    document.addEventListener('submit', onSubmit);

    // Galería de la ficha: las miniaturas cambian la imagen principal.
    document.addEventListener('click', (event) => {
        const thumb = event.target.closest('[data-gallery-thumb]');
        if (!thumb) return;
        const gallery = thumb.closest('[data-gallery]');
        const main = gallery && gallery.querySelector('[data-gallery-main]');
        if (!main) return;

        main.src = thumb.dataset.galleryThumb;
        main.alt = thumb.dataset.galleryLabel || '';
        gallery.querySelectorAll('[data-gallery-thumb]').forEach((item) => {
            const active = item === thumb;
            item.classList.toggle('is-active', active);
            item.setAttribute('aria-pressed', active ? 'true' : 'false');
        });
    });
})();
