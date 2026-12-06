import asyncio
import json
import mimetypes
import os.path
import re
from math import ceil
import os

import aiofiles
import aiohttp

from .sender import Sender
from .story_builder import StoryCardBuilder


class VkSender(Sender):
    _API_VERSION = '5.199'
    _EMPTY_UPLOAD_VALUES = {'', '[]', '{}'}
    # VK allows ~3 API requests/sec — keep concurrent getWallUploadServer bursts below that.
    _CHUNK_SIZE = 3
    # Story link buttons use a restricted vocabulary; link_text outside it is rejected by VK.
    _STORY_ALLOWED_LINK_TEXTS = {
        'to_store', 'vote', 'more', 'book', 'order',
        'enroll', 'fill', 'signup', 'buy', 'ticket',
        'write', 'open', 'learn_more', 'view', 'go_to',
        'contact', 'watch', 'play', 'install', 'read',
    }
    # VK's clickable-sticker link tooltip vocabulary (see dev.vk.ru).
    _STORY_TOOLTIP_OPEN_POST = 'tooltip_open_post'

    def __init__(self, token, group_id):
        self.token = token
        self.group_id = group_id
        self.result = ''

    def _append_result(self, text: str) -> None:
        """Appends a message to result so each message starts on its own line."""
        text = text.strip('\n')
        if not text:
            return
        if self.result:
            self.result += '\n'
        self.result += text

    def _missing_upload_fields(self, upload_data: dict) -> list:
        """Fields of an upload response that are missing or effectively empty."""
        missing = []
        for field in ('photo', 'server', 'hash'):
            value = upload_data.get(field)
            if value is None or str(value).strip() in self._EMPTY_UPLOAD_VALUES:
                missing.append(field)
        return missing

    async def send_article(
            self, title: str = '', text: str ='',
            photos: list | None = None, videos: list | None = None,
            delayed_post_date: int | None = None, story_path: str | None = None,
    ) -> None:
        """
        Sends an article on VK with the specified data
        :param title: Title of article
        :param text: Text of article
        :param photos: List of photo paths
        :param videos: List of video paths
        :param delayed_post_date: Time in Unix timestamp format
        :param story_path: Path to an already rendered story card (published after the post)
        :return: None
        """
        await super().send_article(title=title, text=text, photos=photos, videos=videos)
        if videos is None:
            videos = []
        if photos is None:
            photos = []
        self.result = ''

        article = f'{title}\n\n{text}' if title else text
        attachments = []

        async with aiohttp.ClientSession(trust_env=True, timeout=aiohttp.ClientTimeout(total=300)) as session:
            video_name = title if title else None
            photos, videos, attachments = await self._upload_media(photos, videos, attachments, session, video_name)

            url = f'https://api.vk.ru/method/wall.post'
            params = {
                'owner_id': '-' + self.group_id,
                'from_group': 1,
                'message': article,
                'attachments': ','.join(attachments),
                'access_token': self.token,
                'v': self._API_VERSION
            }

            if delayed_post_date:
                params['publish_date'] = int(delayed_post_date)

            post_id = await self._post_request(params, session, url)

            # If the number of media files is more than 10, send the remaining files
            if photos or videos:
                params['message'] = ' '
                while photos or videos:
                    attachments = []
                    photos, videos, attachments = await self._upload_media(photos, videos, attachments, session)
                    params['attachments'] = ','.join(attachments)
                    await self._post_request(params, session, url)

            if story_path and post_id:
                post_url = f'https://vk.ru/wall-{self.group_id}_{post_id}'
                await self.send_story(
                    path=story_path,
                    link=post_url,
                    link_text='read',
                    clickable_stickers=self._build_story_clickable_stickers(
                        StoryCardBuilder.WIDTH, StoryCardBuilder.HEIGHT, post_url,
                    ),
                    session=session,
                )
            return

    async def repost(self, link: str) -> None:
        """
        Reposts a post from a link like "https://vk.com/wall-123_456" to a specified group
        :param link: Link to post
        :return: None
        """
        if not link.startswith('https://vk.'):
            raise ValueError('Invalid vk link')

        self.result = ''
        obj =  link.split(sep='/')[-1]  # extract from link string like "wall-1337_228"

        async with aiohttp.ClientSession(trust_env=True, timeout=aiohttp.ClientTimeout(total=300)) as session:
            url = f'https://api.vk.ru/method/wall.repost'
            params = {
                'object': obj,
                'group_id': self.group_id,
                'access_token': self.token,
                'v': self._API_VERSION
            }

            await self._post_request(params, session, url)

    async def send_story(
            self, path: str, link: str = '', link_text: str = '',
            clickable_stickers: str = '', session: aiohttp.ClientSession | None = None
    ) -> None:
        """
        Publishes a photo story on behalf of the group, optionally with a link button.
        :param path: Path to the story image
        :param link: Post link like "https://vk.com/wall-123_456" (must be paired with link_text)
        :param link_text: Restricted link-button caption (must be paired with link)
        :param clickable_stickers: Optional JSON object making an image area clickable (best-effort)
        :param session: Optional pre-configured aiohttp.ClientSession (tests inject a fake here)
        :return: None
        """
        # link_text and link_url are only accepted together, and link_text must be from a fixed set.
        if bool(link) != bool(link_text):
            self._append_result('Проблема отправки истории в VK: link_text и link должны указываться вместе')
            return
        if link_text and link_text not in self._STORY_ALLOWED_LINK_TEXTS:
            self._append_result(
                f'Проблема отправки истории в VK: недопустимый link_text "{link_text}", '
                f'допустимые: {", ".join(sorted(self._STORY_ALLOWED_LINK_TEXTS))}'
            )
            return

        owns_session = session is None
        if owns_session:
            session = aiohttp.ClientSession(trust_env=True, timeout=aiohttp.ClientTimeout(total=300))
        try:
            get_url = 'https://api.vk.ru/method/stories.getPhotoUploadServer'
            params = {
                'group_id': self.group_id,
                'access_token': self.token,
                'add_to_news': 1,
                'v': self._API_VERSION,
            }
            if link:
                params['link_text'] = link_text
                params['link_url'] = link
            if clickable_stickers:
                params['clickable_stickers'] = clickable_stickers

            story_upload = await self._upload_story_with_retry(path, get_url, params, session)

            save_url = 'https://api.vk.ru/method/stories.save'
            save_params = {
                'group_id': self.group_id,
                'upload_results': story_upload,
                'access_token': self.token,
                'v': self._API_VERSION,
            }
            if link:
                save_params['link_text'] = link_text
                save_params['link_url'] = link

            async with session.get(save_url, params=save_params, ssl=False) as response:
                data = await response.json()
                if 'error' in data:
                    raise Exception(data['error']['error_msg'])
                if 'response' not in data:
                    raise Exception(f'VK вернул неожиданный ответ stories.save: {data}')

            items = data['response'].get('items') or []
            if not items:
                # VK silently returns an empty result instead of an error when the
                # token lacks the `stories` scope — surface that likely cause.
                raise Exception(
                    'VK вернул пустой ответ stories.save — возможно, у токена нет прав (scope stories)'
                )
            item = items[0]
            self._append_result(f'https://vk.ru/story{item["owner_id"]}_{item["id"]}')

        except FileNotFoundError as e:
            self._append_result(f'Проблема отправки истории в VK: "{path}": {str(e)}')
        except Exception as e:
            self._append_result(f'Проблема отправки истории в VK: {str(e)}')
        finally:
            if owns_session:
                await session.close()

    async def _upload_story_with_retry(
            self, path: str, get_url: str, params: dict, session: aiohttp.ClientSession,
    ) -> str:
        """
        Uploads the story image, fetching a fresh single-use upload URL per attempt.
        Retries only the upload stage; stories.save is called once by the caller.
        :param path: Path to the story image
        :param get_url: URL of stories.getPhotoUploadServer method
        :param params: Request parameters for getPhotoUploadServer
        :param session: aiohttp.ClientSession object
        :return: upload_result string for stories.save
        """
        last_error = None
        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            try:
                async with session.get(get_url, params=params, ssl=False) as response:
                    data = await response.json()

                if 'clickable_stickers' in params and 'error' in data:
                    # The `link` sticker type is under-documented; if VK rejects it,
                    # retry without clickable_stickers so the story still publishes.
                    self._append_result(
                        f'Предупреждение VK: clickable_stickers отклонены '
                        f'({data["error"].get("error_msg", "")}); публикуем без них'
                    )
                    params.pop('clickable_stickers', None)
                    async with session.get(get_url, params=params, ssl=False) as response:
                        data = await response.json()

                if 'error' in data:
                    raise Exception(f'Ошибка получения URL для загрузки истории {data["error"]["error_msg"]}')
                if 'response' not in data or 'upload_url' not in data['response']:
                    raise Exception(f'VK не вернул upload_url: {data}')
                upload_url = data['response']['upload_url']

                upload_result = await self._upload_story_to_server(path, upload_url, session)
                if 'response' not in upload_result or 'upload_result' not in upload_result['response']:
                    raise Exception(f'VK не вернул upload_result: {upload_result}')
                return upload_result['response']['upload_result']
            except FileNotFoundError:
                # Missing files never appear on retry — fail fast with one clear message.
                raise
            except Exception as e:
                last_error = e
                if attempt < max_attempts:
                    await asyncio.sleep(1)

        raise Exception(f'не удалось загрузить историю после {max_attempts} попыток: {last_error}')

    async def _upload_story_to_server(self, path: str, upload_url: str, session: aiohttp.ClientSession) -> dict:
        """
        Uploads the story image to upload_url.
        :param path: Path to the story image
        :param upload_url: URL from stories.getPhotoUploadServer
        :param session: aiohttp.ClientSession object
        :return: Upload result dict for stories.save
        """
        mime_type, _ = mimetypes.guess_type(path)
        if mime_type is None:
            mime_type = 'multipart/form-data'

        async with aiofiles.open(path, 'rb') as f:
            photo_bytes = await f.read()

        form = aiohttp.FormData()
        form.add_field(
            'file',
            photo_bytes,
            filename=os.path.basename(path),
            content_type=mime_type,
        )

        async with session.post(upload_url, data=form, ssl=False) as response:
            text = await response.text()

        return json.loads(text)

    async def _post_request(self, params: dict, session: aiohttp.ClientSession, url: str) -> None:
        """
        Makes a request to VK based on the given parameters
        :param params: Request parameters
        :param session: aiohttp.ClientSession object
        :param url: URL of API method
        :return: None
        """
        data = None
        try:
            async with session.post(url, data=params, ssl=False) as response:
                data = await response.read()
                data = json.loads(data)

                if 'error' in data:
                    raise Exception(data["error"]["error_msg"])

                self._append_result(f'https://vk.ru/wall-{self.group_id}_{data["response"]["post_id"]}')

                return data["response"]["post_id"]

        except json.decoder.JSONDecodeError:
            if data:
                # Extracting title from error html page
                match = re.search('<title>(.*?)</title>', data.decode(encoding='utf-8'), re.DOTALL)
                error_text = match.group(1) if match else 'Неизвестная ошибка'
            else:
                error_text = 'Неизвестная ошибка'
            self._append_result(f'Проблема отправки статьи в VK: {error_text}')

            return None
        except Exception as e:
            self._append_result(f'Проблема отправки статьи в VK: {str(e)}')

            return None

    async def _upload_media(self, pics: list, vids: list, attachmnts: list, 
        session: aiohttp.ClientSession, video_name: str | None  = None) -> tuple:
        """
        Determines the order in which photos and videos are loaded
        :param pics: List of photo paths
        :param vids: List of video paths
        :param attachmnts: List of previously uploaded media
        :param session: aiohttp.ClientSession object
        :param video_name: Custom name of uploaded video
        :return: List of not uploaded photos, videos and list of ID's uploaded media
        """
        if ceil((len(pics) + len(vids)) / 10) == 1:
            if vids:
                for vid in vids:
                    attachmnts += await self._upload_video(vid, session, video_name)
                vids = []
            if pics:
                attachmnts += await self._upload_photos(pics, session)
                pics = []
        else:
            # First 10 items are sent first, after sending all the others
            sizeof_media = 10
            if vids:
                if len(vids) <= 10:
                    for vid in vids:
                        attachmnts += await self._upload_video(vid, session)
                    sizeof_media -= len(vids)
                    vids = []
                else:
                    for vid in vids[:10]:
                        attachmnts += await self._upload_video(vid, session)
                    sizeof_media = 0
                    vids = vids[10:]

            if pics:
                if len(pics) <= sizeof_media:
                    attachmnts += await self._upload_photos(pics, session)
                    pics = []
                else:
                    attachmnts += await self._upload_photos(pics[:sizeof_media], session)
                    pics = pics[sizeof_media:]

        return pics, vids, attachmnts

    async def _upload_photos(self, photos: list[str], session: aiohttp.ClientSession) -> list[str]:
        """
        Main method for uploading photos to VK
        :param photos: List of photo paths
        :param session: aiohttp.ClientSession object
        :return: List of id's of successfully uploaded photos
        """
        attachments = []

        get_url = f'https://api.vk.ru/method/photos.getWallUploadServer'
        params = {
            'group_id': self.group_id,
            'access_token': self.token,
            'v': '5.131'
        }

        # VK's getWallUploadServer upload_url is single-use, so each photo (and each
        # retry attempt) needs its own fresh URL — _upload_photo_with_retry fetches one
        # per photo. Photos upload in chunks of 3 to cut wall-clock time; saves stay
        # sequential so attachments keep their input order.
        for start in range(0, len(photos), self._CHUNK_SIZE):
            chunk = photos[start:start + self._CHUNK_SIZE]
            upload_datas = await asyncio.gather(*(
                self._upload_photo_with_retry(photo, get_url, params, session) for photo in chunk
            ))
            for upload_data in upload_datas:
                if not upload_data:
                    continue
                attach = await self._save_photo(upload_data, session)
                if attach:
                    attachments.append(attach)

            if start + self._CHUNK_SIZE < len(photos):
                await asyncio.sleep(1)

        return attachments

    async def _upload_photo_with_retry(self, photo: str, get_url: str, params: dict, session: aiohttp.ClientSession) -> dict:
        """
        Uploads a photo to VK, fetching a fresh single-use upload URL per attempt.
        :param photo: Path to photo
        :param get_url: URL of photos.getWallUploadServer method
        :param params: Request parameters for getWallUploadServer
        :param session: aiohttp.ClientSession object
        :return: Upload data for photos.saveWallPhoto, or {} on failure
        """
        last_error = None
        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            try:
                async with session.get(get_url, params=params, ssl=False) as response:
                    data = await response.json()
                    if 'error' in data:
                        raise Exception(f'Ошибка получения URL для загрузки фото {data["error"]["error_msg"]}')
                    upload_url = data['response']['upload_url']

                upload_data = await self._upload_photo_to_server(photo, upload_url, session)
                missing = self._missing_upload_fields(upload_data)
                if missing:
                    raise Exception(f'VK не вернул обязательные поля {missing}: {upload_data}')
                return upload_data
            except FileNotFoundError as e:
                # Missing files never appear on retry — fail fast with one clear message.
                self._append_result(f'Проблема загрузки фото в VK: "{photo}": {str(e)}')
                return {}
            except Exception as e:
                last_error = e
                if attempt < max_attempts:
                    await asyncio.sleep(1)

        self._append_result(f'Проблема загрузки фото в VK: "{photo}": {str(last_error)}')
        return {}

    async def _upload_photo_to_server(self, photo: str, upload_url: str, session: aiohttp.ClientSession) -> dict:
        """
        Uploads a photo to upload_url and returns the data for later saving
        :param photo: Path to photo
        :param upload_url: URL obtained by the method photos.getWallUploadServer
        :param session: aiohttp.ClientSession object
        :return: Data for later saving by self._save_photo method
        """
        mime_type, _ = mimetypes.guess_type(photo)
        if mime_type is None:
            mime_type = 'multipart/form-data'
            # mime_type = 'application/octet-stream'

        async with aiofiles.open(photo, 'rb') as f:
            photo_bytes = await f.read()

        form = aiohttp.FormData()
        form.add_field(
            'photo',
            photo_bytes,
            filename=os.path.basename(photo),
            content_type=mime_type
        )

        async with session.post(upload_url, data=form, ssl=False) as response:
            text = await response.text()

        return json.loads(text)

    async def _save_photo(self, upload_data: dict, session: aiohttp.ClientSession) -> str | None:
        """
        Save photo by photos.saveWallPhoto method
        :param upload_data: Data of uploaded photo
        :param session: aiohttp.ClientSession object
        :return: ID of saved photo
        """
        try:
            required_fields = ('photo', 'server', 'hash')
            missing = [field for field in required_fields if field not in upload_data]
            if missing:
                raise Exception(f'VK не вернул обязательные поля {missing}: {upload_data}')

            save_url = 'https://api.vk.ru/method/photos.saveWallPhoto'
            params = {
                'group_id': self.group_id,
                'photo': upload_data['photo'],
                'server': upload_data['server'],
                'hash': upload_data['hash'],
                'access_token': self.token,
                'v': '5.131'
            }

            async with session.get(save_url, params=params, ssl=False) as response:
                data = await response.json()

            if 'error' in data:
                raise Exception(data['error']['error_msg'])

            photo_info = data['response'][0]
            return f"photo{photo_info['owner_id']}_{photo_info['id']}"
        except Exception as e:
            self._append_result(f'Ошибка сохранения фото в VK: {str(e)}')
            return None

    async def _upload_video(self, video: str, session: aiohttp.ClientSession, name: str | None = None,) -> list:
        """
        Uploads and saves a video in VK
        :param video: Path to video
        :param session: aiohttp.ClientSession object
        :param name: Custom name of video
        :return: ID of uploaded video
        """
        url = 'https://api.vk.ru/method/video.save'
        params = {
            'access_token': self.token,
            'group_id': self.group_id,
            'v': self._API_VERSION
        }
        if name:
            params['name'] = name

        attachments = []

        try:
            async with session.get(url, params=params, ssl=False) as response:
                data = await response.json()
                if 'error' in data:
                    raise Exception(f'Ошибка получения URL для загрузки видео: {data["error"]["error_msg"]}')
                else:
                    upload_url = data['response']['upload_url']

            mime_type, _ = mimetypes.guess_type(video)
            if mime_type is None:
                mime_type = 'video/mp4'

            form = aiohttp.FormData()
            async with aiofiles.open(video, 'rb') as f:
                form.add_field(
                    'video_file',
                    await f.read(),
                    filename=video,
                    content_type=mime_type
                )

            async with session.post(upload_url, data=form, ssl=False) as response:
                data = await response.json()
                if 'error' in data:
                    raise Exception(f'Проблема загрузки видео: {data["error"]["error_msg"]}')
                else:
                    video_id = data['video_id']
                    owner_id = data['owner_id']
                    attachments.append(f'video{owner_id}_{video_id}')

            return attachments

        except Exception as e:
            self._append_result(f'Проблема отправки видео в VK: {str(e)}')
            return []

    def _build_story_clickable_stickers(self, width: int, height: int, link: str) -> str:
        """
        Строит JSON-объект clickable_stickers, делающий всю область истории кликабельной.

        :param width: Ширина загружаемого изображения истории
        :param height: Высота загружаемого изображения истории
        :param link: Ссылка для перехода (например, на пост)
        :return: JSON-строка для параметра clickable_stickers
        """
        return json.dumps({
            'original_width': width,
            'original_height': height,
            'clickable_stickers': [
                {
                    'type': 'link',
                    'link': link,
                    'tooltip_text_key': self._STORY_TOOLTIP_OPEN_POST,
                    'clickable_area': [
                        {'x': 0, 'y': 0},
                        {'x': width, 'y': 0},
                        {'x': width, 'y': height},
                        {'x': 0, 'y': height},
                    ],
                }
            ],
        })
