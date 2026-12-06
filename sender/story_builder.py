import ctypes
import os
import sys

import av
import regex


def _preload_fribidi() -> None:
    """
    Загружает поставляемую FriBiDi до импорта PIL.

    Pillow решает, доступен ли raqm, ровно один раз при импорте
    PIL._imagingft, поэтому без предзагрузки флаги-эмодзи (🇷🇺) рисуются
    двумя отдельными символами.
    """
    if os.name != 'nt':
        return
    base_dir = getattr(
        sys, '_MEIPASS', os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    )
    try:
        ctypes.CDLL(os.path.join(base_dir, 'font', 'fribidi', 'libfribidi-0.dll'))
    except OSError:
        # Без DLL карточка соберётся, но флаги останутся двумя символами.
        pass


_preload_fribidi()

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, features  # noqa: E402

# С raqm Pillow шейпит флаги, ZWJ-последовательности, тона кожи и клавиши.
HAS_RAQM = bool(features.check("raqm"))

# Графемные кластеры: составные эмоджи не разбиваются на отдельные символы.
_GRAPHEME_RE = regex.compile(r"\X")
_EMOJI_RE = regex.compile(
    r"\p{Extended_Pictographic}"
    r"|\p{Regional_Indicator}"
    r"|\p{Emoji_Presentation}"
    # Комбинирующая клавиша-обводка (1️⃣): её рисует только Noto.
    r"|\u20e3"
)


def _system_font_dir() -> str | None:
    """Каталог системных шрифтов текущей ОС (или None, если он не найден)."""
    candidates = (
        os.path.join(os.environ.get('WINDIR', 'C:/Windows'), 'Fonts'),
        '/System/Library/Fonts',
        '/Library/Fonts',
        '/usr/share/fonts/truetype',
        os.path.expanduser('~/.fonts'),
    )
    for path in candidates:
        if os.path.isdir(path):
            return path
    return None


class StoryCardBuilder:
    """Готовит изображение для публикации в сторис любой соцсети."""

    WIDTH = 1080
    HEIGHT = 1920
    MARGIN = 90
    TITLE_COLOR = '#FFFFFF'
    TITLE_RESERVE = 420
    # Фон — вертикальный градиент от светлого сверху к насыщенному снизу.
    BG_TOP_COLOR = (0x33, 0x99, 0xFF)
    BG_BOTTOM_COLOR = (0x00, 0x55, 0xCC)
    # Мягкая тень заголовка для читаемости на любом фото.
    TITLE_SHADOW_COLOR = (0, 0, 0, 115)
    TITLE_SHADOW_OFFSET = (0, 3)
    TITLE_SHADOW_BLUR = 6
    # Фото со скруглёнными углами и мягкой тенью.
    PHOTO_RADIUS = 24
    PHOTO_SHADOW_COLOR = (0, 0, 0, 140)
    PHOTO_SHADOW_OFFSET = (0, 10)
    PHOTO_SHADOW_BLUR = 16
    # CBDT-сборка Noto Color Emoji открывается только в «родном» кегле;
    # эмодзи рисуются в нём и уменьшаются до размера заголовка.
    EMOJI_NATIVE_PPEM = 109

    @staticmethod
    def _renders_emoji(font) -> bool:
        """
        Проверяет, что шрифт действительно рисует эмодзи.

        COLRv1/SVG-сборки эмодзи-шрифтов загружаются без ошибок, но либо
        рисуют пустоту, либо падают с OSError на SVG-глифах, поэтому такой
        шрифт нельзя использовать для карточки.
        """
        # Сердце с VS16 проверяет подстановку GSUB, огонь — обычный глиф.
        for glyph in ("\u2764\ufe0f", "\U0001F525"):
            probe = Image.new("L", (192, 128), 0)
            try:
                ImageDraw.Draw(probe).text(
                    (8, 8), glyph, font=font, fill=255, embedded_color=True
                )
            except (TypeError, ValueError):
                # Шрифт без цветных таблиц — проверяем монохромный вывод.
                probe = Image.new("L", (192, 128), 0)
                try:
                    ImageDraw.Draw(probe).text((8, 8), glyph, font=font, fill=255)
                except (OSError, TypeError, ValueError):
                    return False
            except OSError:
                return False
            if probe.getbbox() is None:
                return False
        return True

    def create(self, title: str, photo_path: str, output_path: str) -> str:
        """
        Creates a vertical Story with a photo and a headline, using a separate font for emojis.

        :param title: Title of post
        :param photo_path: Path to Story photo
        :param output_path: Where temporary Story image will be saved
        :return: Path to the saved image
        """

        width, height = self.WIDTH, self.HEIGHT
        margin = self.MARGIN

        image = self._build_gradient(width, height)
        draw = ImageDraw.Draw(image)

        # Каталог шрифтов, поставляемых вместе с приложением.
        font_dir = os.path.join(
            getattr(sys, '_MEIPASS', os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            'font',
        )

        # Основной шрифт
        regular_candidates = [os.path.join(font_dir, 'Inter', 'Inter_28pt-Bold.ttf')]

        # Шрифт эмоджи. Поставляемая CBDT-сборка идёт первой: Segoe UI Emoji
        # не содержит глифов флагов и рисует 🇷🇺 как две буквы «RU».
        emoji_candidates = [
            os.path.join(font_dir, 'Noto_Color_Emoji', 'NotoColorEmoji-Regular.ttf')
        ]

        system_font_dir = _system_font_dir()
        if system_font_dir:
            regular_candidates += [
                os.path.join(system_font_dir, 'seguisb.ttf'),
                os.path.join(system_font_dir, 'arialbd.ttf'),
                os.path.join(system_font_dir, 'noto', 'NotoSans-Bold.ttf'),
                os.path.join(system_font_dir, 'dejavu', 'DejaVuSans-Bold.ttf'),
            ]
            emoji_candidates += [
                os.path.join(system_font_dir, 'seguiemj.ttf'),
                os.path.join(system_font_dir, 'Apple Color Emoji.ttc'),
                os.path.join(system_font_dir, 'noto', 'NotoColorEmoji.ttf'),
                os.path.join(system_font_dir, 'NotoColorEmoji.ttf'),
            ]

        font_size = 58
        emoji_font_size = font_size

        def load_font(candidates, size):
            for font_path in candidates:
                try:
                    return ImageFont.truetype(font_path, size)
                except (OSError, ValueError):
                    continue
            return ImageFont.load_default()

        def load_emoji_font(candidates, size):
            """Первый шрифт, который успешно загружается и реально рисует эмодзи.

            CBDT-шрифты (Noto Color Emoji v2.051) открываются только в родном
            кегле, поэтому сначала пробуем нужный размер, затем нативный.
            """
            for font_path in candidates:
                for candidate_size in (size, self.EMOJI_NATIVE_PPEM):
                    try:
                        candidate = ImageFont.truetype(
                            font_path,
                            candidate_size,
                            **({"layout_engine": ImageFont.Layout.RAQM} if HAS_RAQM else {}),
                        )
                    except (OSError, ValueError):
                        continue
                    if self._renders_emoji(candidate):
                        return candidate
            return None

        font = load_font(regular_candidates, font_size)
        emoji_font = load_emoji_font(emoji_candidates, emoji_font_size)

        # CBDT-шрифт рисует эмодзи только в родном кегле; ширину и высоту
        # пересчитываем в размер заголовка. У системных шрифтов они совпадают.
        emoji_native_size = (
            max(1, getattr(emoji_font, 'size', emoji_font_size))
            if emoji_font is not None
            else emoji_font_size
        )
        emoji_scale = emoji_font_size / emoji_native_size
        emoji_native_metrics = (
            emoji_font.getmetrics() if emoji_font is not None and emoji_scale != 1 else None
        )

        def get_font(cluster: str):
            if emoji_font is None or not _EMOJI_RE.search(cluster):
                return font
            return emoji_font

        def split_keycap(cluster: str) -> tuple[str, str | None]:
            """
            Разбирает клавишу-эмодзи (1️⃣) на источник и подпись.

            С raqm цифра и обводка U+20E3 сливаются в один глиф, поэтому
            подпись не нужна. Без raqm рисуется только квадрат клавиши,
            а цифра дописывается поверх.
            """
            if HAS_RAQM or "\u20e3" not in cluster:
                return cluster, None
            base = "".join(c for c in cluster if c not in ("\ufe0f", "\u20e3"))
            return "\u20e3", base or None

        def normalize_emoji_cluster(cluster: str) -> str:
            """
            Убирает модификаторы, которые Pillow без libraqm не объединяет с
            базовым глифом: VS16 рисуется пустым пробелом, тон кожи — пустым
            квадратом. С raqm кластер шейпится целиком и не трогается.
            """
            source, _ = split_keycap(cluster)
            if HAS_RAQM:
                return source
            for modifier in ("\ufe0f",) + tuple(chr(c) for c in range(0x1F3FB, 0x1F400)):
                source = source.replace(modifier, "")
            return source

        def measure_cluster(cluster: str) -> float:
            selected_font = get_font(cluster)
            if selected_font is emoji_font:
                cluster = normalize_emoji_cluster(cluster)
                try:
                    return draw.textlength(
                        cluster, font=emoji_font, embedded_color=True
                    ) * emoji_scale
                except (OSError, TypeError, ValueError):
                    pass
            try:
                return draw.textlength(
                    cluster,
                    font=selected_font,
                    embedded_color=(selected_font is emoji_font),
                )
            except (OSError, TypeError, ValueError):
                return draw.textlength(cluster, font=selected_font)

        def render_emoji_tile(cluster: str, fill) -> Image.Image:
            """Рисует кластер в родном кегле шрифта и уменьшает до заголовка."""
            advance = max(1, round(emoji_font.getlength(cluster)))
            native_height = emoji_native_metrics[0] + emoji_native_metrics[1]
            tile = Image.new("RGBA", (advance, native_height), (0, 0, 0, 0))
            ImageDraw.Draw(tile).text(
                (0, 0), cluster, font=emoji_font, fill=fill, embedded_color=True
            )
            return tile.resize(
                (
                    max(1, round(tile.width * emoji_scale)),
                    max(1, round(tile.height * emoji_scale)),
                ),
                Image.Resampling.LANCZOS,
            )

        def measure_text(text: str) -> float:
            return sum(measure_cluster(cluster) for cluster in _GRAPHEME_RE.findall(text))

        def draw_mixed_text(
            text: str,
            x: float,
            y: float,
            target_image: Image.Image,
            fill,
            *,
            skip_emoji: bool = False,
        ) -> None:
            """Draws text, switching the font for each emoji.

            skip_emoji используется для слоя тени: у цветных эмодзи нет годной
            монохромной копии, поэтому их тень пропускается.
            """
            target_draw = ImageDraw.Draw(target_image)
            for cluster in _GRAPHEME_RE.findall(text):
                selected_font = get_font(cluster)

                if skip_emoji and selected_font is emoji_font:
                    x += measure_cluster(cluster)
                    continue

                if selected_font is emoji_font and emoji_native_metrics is not None:
                    # CBDT-шрифт: кластер рендерится в родном кегле и
                    # уменьшается; верх строки совпадает с верхом текста.
                    source = normalize_emoji_cluster(cluster)
                    tile = render_emoji_tile(source, fill)
                    target_image.paste(tile, (round(x), round(y)), tile)
                    caption = split_keycap(cluster)[1]
                    if caption and not skip_emoji:
                        # Цифра клавиши по центру её квадрата.
                        tile_box = tile.getchannel("A").getbbox()
                        target_draw.text(
                            (
                                x + tile_box[0]
                                + (tile_box[2] - tile_box[0] - draw.textlength(caption, font=font)) / 2,
                                y + (tile_box[1] + tile_box[3] - font_size) / 2,
                            ),
                            caption,
                            font=font,
                            fill=fill,
                        )
                    x += measure_cluster(cluster)
                    continue

                kwargs = {"embedded_color": True} if selected_font is emoji_font else {}

                try:
                    target_draw.text(
                        (round(x), round(y)),
                        cluster,
                        font=selected_font,
                        fill=fill,
                        **kwargs,
                    )
                except OSError:
                    # Эмодзи-шрифт не смог отрисовать кластер (например,
                    # SVG-глиф) — рисуем его основным шрифтом, чтобы
                    # карточка не теряла часть заголовка.
                    target_draw.text(
                        (round(x), round(y)),
                        cluster,
                        font=font,
                        fill=fill,
                    )
                except (TypeError, ValueError):
                    # Для шрифтов, которые не поддерживают цветной вывод.
                    target_draw.text(
                        (round(x), round(y)),
                        cluster,
                        font=selected_font,
                        fill=fill,
                    )

                x += measure_cluster(cluster)

        # Фото с гарантированными полями и резервом под заголовок.
        photo_area_w = width - 2 * margin
        photo_area_h = height - 2 * margin - self.TITLE_RESERVE

        with Image.open(photo_path) as source:
            photo = ImageOps.contain(
                source.convert("RGB"),
                (photo_area_w, photo_area_h),
                method=Image.Resampling.LANCZOS,
            )

        photo_x = (width - photo.width) // 2
        photo_y = margin + (photo_area_h - photo.height) // 2

        # Слой фото со скруглёнными углами и мягкая тень под ним.
        photo_layer = Image.new("RGBA", (photo.width, photo.height), (0, 0, 0, 0))
        photo_mask = Image.new("L", (photo.width, photo.height), 0)
        ImageDraw.Draw(photo_mask).rounded_rectangle(
            (0, 0, photo.width - 1, photo.height - 1),
            radius=self.PHOTO_RADIUS,
            fill=255,
        )
        photo_layer.paste(photo, (0, 0), photo_mask)

        # Тень рисуется на увеличенном холсте, иначе размытие обрезается по краю фото.
        pad = self.PHOTO_SHADOW_BLUR * 2
        shadow_mask = Image.new("L", (photo.width + 2 * pad, photo.height + 2 * pad), 0)
        ImageDraw.Draw(shadow_mask).rounded_rectangle(
            (pad, pad, pad + photo.width - 1, pad + photo.height - 1),
            radius=self.PHOTO_RADIUS,
            fill=255,
        )
        shadow_mask = shadow_mask.filter(
            ImageFilter.GaussianBlur(self.PHOTO_SHADOW_BLUR)
        )
        shadow_layer = Image.new("RGBA", shadow_mask.size, (0, 0, 0, 0))
        shadow_layer.paste(self.PHOTO_SHADOW_COLOR, (0, 0), shadow_mask)

        shadow_x = photo_x - pad + self.PHOTO_SHADOW_OFFSET[0]
        shadow_y = photo_y - pad + self.PHOTO_SHADOW_OFFSET[1]
        image.paste(shadow_layer, (shadow_x, shadow_y), shadow_layer)
        image.paste(photo_layer, (photo_x, photo_y), photo_layer)

        # Заголовок без основного текста поста.
        title = title.strip() or "Новая публикация"

        text_y = photo_y + photo.height + 40
        max_width = photo_area_w

        # Перенос по словам с учётом ширины обоих шрифтов.
        words = title.split()
        lines = []
        current_line = ""

        for word in words:
            candidate = f"{current_line} {word}".strip()

            if measure_text(candidate) <= max_width:
                current_line = candidate
            else:
                if current_line:
                    lines.append(current_line)
                    current_line = word
                else:
                    # Очень длинное слово — переносим по графемам.
                    fragment = ""
                    for cluster in _GRAPHEME_RE.findall(word):
                        candidate_fragment = fragment + cluster
                        if (
                            fragment
                            and measure_text(candidate_fragment) > max_width
                        ):
                            lines.append(fragment)
                            fragment = cluster
                        else:
                            fragment = candidate_fragment
                    current_line = fragment

        if current_line:
            lines.append(current_line)

        # Ограничиваем количество строк.
        max_lines = 5
        truncated = len(lines) > max_lines
        lines = lines[:max_lines]

        if truncated and lines:
            last = lines[-1]
            while last and measure_text(last + "…") > max_width:
                last = "".join(_GRAPHEME_RE.findall(last)[:-1])
            lines[-1] = last + "…"

        # Высота строки берётся из метрик основного шрифта.
        font_bbox = font.getbbox("Абу")
        line_height = max(font_size + 12, font_bbox[3] - font_bbox[1] + 12)

        def draw_lines(target_image, fill, top_y: float, **kwargs) -> None:
            for index, line in enumerate(lines):
                draw_mixed_text(
                    line,
                    (width - measure_text(line)) / 2,
                    top_y + index * line_height,
                    target_image,
                    fill,
                    **kwargs,
                )

        # Сначала рисуем тень на отдельном слое, размываем и подкладываем под текст.
        shadow_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw_lines(
            shadow_layer,
            self.TITLE_SHADOW_COLOR,
            text_y + self.TITLE_SHADOW_OFFSET[1],
            skip_emoji=True,
        )

        blurred_shadow = shadow_layer.filter(
            ImageFilter.GaussianBlur(self.TITLE_SHADOW_BLUR)
        )
        image.paste(blurred_shadow, (0, 0), blurred_shadow)

        draw_lines(image, self.TITLE_COLOR, text_y)

        image.save(output_path, "JPEG", quality=92, optimize=True)
        return output_path

    def extract_video_frame(self, video_path: str, output_path: str, timestamp: float = 1.0) -> str:
        """
        Извлекает кадр из видео на отметке timestamp и сохраняет его как JPEG.

        :param video_path: Путь к файлу видео
        :param output_path: Куда сохранить кадр
        :param timestamp: Отметка в секундах (по умолчанию 1.0 с)
        :return: Путь к сохранённому кадру
        """
        with av.open(video_path) as container:
            stream = container.streams.video[0]
            stream.thread_type = 'AUTO'

            # Seek ставит декодер на ближайший ключевой кадр; точную отметку
            # добираем перебором декодированных кадров по времени.
            container.seek(int(timestamp / float(stream.time_base)), stream=stream)
            frame = next(
                (f for f in container.decode(stream) if f.time is not None and f.time >= timestamp),
                None,
            )
            if frame is None:
                # Видео короче timestamp — берём первый доступный кадр.
                container.seek(0, stream=stream)
                frame = next(container.decode(stream))

        frame.to_image().convert('RGB').save(output_path, 'JPEG', quality=92)
        return output_path

    def _build_gradient(self, width: int, height: int) -> Image.Image:
        """Фон карточки — вертикальный градиент top→bottom цветов."""
        top = self.BG_TOP_COLOR
        bottom = self.BG_BOTTOM_COLOR
        column = Image.new("RGB", (1, height))
        pixels = column.load()
        # При height == 1 интерполировать некуда — избегаем деления на ноль.
        denominator = height - 1 if height > 1 else 1
        for y in range(height):
            ratio = y / denominator
            pixels[0, y] = tuple(
                round(top[i] + (bottom[i] - top[i]) * ratio) for i in range(3)
            )
        # Растягиваем столбец на всю ширину за один вызов.
        return column.resize((width, height))
