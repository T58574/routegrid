# Session 28 — 2026-02-27 — Glassmorphism UI Redesign

## Что сделано

FEAT: Полный редизайн Web UI в стиле premium glassmorphism dark theme
- Введена CSS дизайн-система на переменных (20+ custom properties: цвета, тени, blur, радиусы)
- Body: 3-слойный radial-gradient фон (purple + teal на #060609), `background-attachment: fixed`
- Header, sidebar, input area: `backdrop-filter: blur(16-20px)` + полупрозрачные фоны
- Cards: glass background + hover glow (gradient line сверху через `::before` pseudo-element)
- Modals: `blur(24px)` + глубокая тень + purple glow
- User messages: `linear-gradient(135deg, purple → deep purple)` + усиленная тень
- Bot messages: glass effect + card shadow + backdrop-filter
- Progress bars: gradient fills вместо solid + glow shadow по цвету
- Send button: gradient purple + hover lift effect (translateY)
- Logo: двойной text-shadow glow (24px + 48px)
- Tool chips, кнопки: `blur(8px)` + accent glow на hover
- Toggle switches: glow при активном состоянии
- Notification toasts: glass + accent glow
- Все transition'ы приведены к единому `ease` timing

FEAT: Подключен шрифт Inter через Google Fonts CDN (400/500/600/700 weights)

FIX: Ранее ряд CSS-переменных (--accent, --border, --text-muted и др.) использовались в стилях STT provider кнопок, но не были определены в :root — теперь все определены

## Новые файлы
- нет

## Изменённые файлы
- `web/css/style.css` — полная переработка (1479 → 1633 строк), CSS variables, glassmorphism
- `web/index.html` — добавлены Inter font CDN links (preconnect + stylesheet)

## Конфиг
Без изменений.

## Известные проблемы / TODO
- [ ] Можно добавить subtle noise texture через SVG data URI (опционально, для ещё большей глубины)
- [ ] Fira Code шрифт для code блоков тоже можно подключить через CDN (сейчас system fallback)
