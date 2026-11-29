import os
import sys

import av
import regex
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps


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

        # Основной шрифт: поставляемый Inter, затем системные.
        regular_candidates = [os.path.join(font_dir, 'Inter_28pt-Bold.ttf')]

        # Шрифт эмоджи: отдельного поставляемого файла нет, только системный.
        emoji_candidates = []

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
                os.path.join(system_font_dir, 'noto', 'NotoColorEmoji.ttf'),
                os.path.join(system_font_dir, 'noto', 'NotoEmoji-Regular.ttf'),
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

        font = load_font(regular_candidates, font_size)
        emoji_font = load_font(emoji_candidates, emoji_font_size)

        # Разбиваем строку на графемные кластеры, чтобы не разделять
        # составные эмоджи на отдельные Unicode-символы.
        emoji_pattern = regex.compile(
            r"\p{Extended_Pictographic}"
            r"|\p{Regional_Indicator}"
            r"|\p{Emoji_Presentation}"
        )

        def is_emoji(cluster: str) -> bool:
            return bool(emoji_pattern.search(cluster))

        def get_font(cluster: str):
            return emoji_font if is_emoji(cluster) else font

        def measure_cluster(cluster: str) -> float:
            selected_font = get_font(cluster)
            try:
                return draw.textlength(
                    cluster,
                    font=selected_font,
                    embedded_color=(selected_font is emoji_font),
                )
            except (TypeError, ValueError):
                return draw.textlength(cluster, font=selected_font)

        def measure_text(text: str) -> float:
            return sum(
                measure_cluster(cluster)
                for cluster in regex.findall(r"\X", text)
            )

        def draw_mixed_text(
            text: str,
            x: float,
            y: float,
            target_draw: ImageDraw.ImageDraw,
            fill,
            *,
            skip_emoji: bool = False,
        ) -> None:
            """Draws text, switching the font for each emoji.

            skip_emoji используется для слоя тени: у цветных эмодзи нет годной
            монохромной копии, поэтому их тень пропускается.
            """
            for cluster in regex.findall(r"\X", text):
                selected_font = get_font(cluster)

                if not (skip_emoji and selected_font is emoji_font):
                    kwargs = {}

                    if selected_font is emoji_font:
                        kwargs["embedded_color"] = True

                    try:
                        target_draw.text(
                            (round(x), round(y)),
                            cluster,
                            font=selected_font,
                            fill=fill,
                            **kwargs,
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
                    for cluster in regex.findall(r"\X", word):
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
                clusters = regex.findall(r"\X", last)
                last = "".join(clusters[:-1])
            lines[-1] = last + "…"

        # Высота строки берётся из метрик основного шрифта.
        font_bbox = font.getbbox("Абу")
        line_height = max(font_size + 12, font_bbox[3] - font_bbox[1] + 12)

        title_y = text_y

        # Сначала рисуем тень на отдельном слое, размываем и подкладываем под текст.
        shadow_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        shadow_draw = ImageDraw.Draw(shadow_layer)
        for line in lines:
            draw_mixed_text(
                line,
                (width - measure_text(line)) / 2,
                title_y + self.TITLE_SHADOW_OFFSET[1],
                shadow_draw,
                self.TITLE_SHADOW_COLOR,
                skip_emoji=True,
            )
            title_y += line_height

        blurred_shadow = shadow_layer.filter(
            ImageFilter.GaussianBlur(self.TITLE_SHADOW_BLUR)
        )
        image.paste(blurred_shadow, (0, 0), blurred_shadow)

        for line in lines:
            draw_mixed_text(
                line,
                (width - measure_text(line)) / 2,
                text_y,
                draw,
                self.TITLE_COLOR,
            )
            text_y += line_height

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
