import json
import mimetypes
import os.path
from typing import Optional, List

import aiofiles
import aiohttp

from .sender import Sender


class OkSender(Sender):
    def __init__(self, access_token=None, application_key=None, application_secret_key=None, group_id=None):
        self.access_token = access_token
        self.application_key = application_key
        self.application_secret_key = application_secret_key
        self.group_id = group_id
        self.result = None
        self.api_url = 'https://api.ok.ru/fb.do'

    async def send_article(
            self,
            title: str = '',
            text: str = '',
            photos: Optional[List[str]] = None,
            videos: Optional[List[str]] = None,
            delayed_post_date: Optional[int] = None,
            story_path: Optional[str] = None
    ) -> None:
        """
        Publishes article in OK.ru
        :param title: Article title
        :param text: Article text
        :param photos: List of paths to photos
        :param videos: List of video paths
        :param delayed_post_date: Unix timestamp for delayed publication
        :param story_path: Path to an already rendered story card (published after the post)
        """
        await super().send_article(title=title, text=text, photos=photos, videos=videos)

        self.result = ''

        if photos is None:
            photos = []
        if videos is None:
            videos = []

        article = f'{title}\n\n{text}' if title else text

        attachments = {
            'media': [
                {
                    'type': 'text',
                    'text': article
                }
            ]
        }

        if delayed_post_date:
            attachments['publishAtMs'] = delayed_post_date * 1000

        async with aiohttp.ClientSession() as session:
            video_ids = []
            for video_path in videos:
                video_name = title if title else None
                video_id = await self._upload_video(session, video_path, video_name)
                if video_id:
                    video_ids.append(video_id)
            if video_ids:
                attachments['media'].append({'type': 'movie', 'list': [{'id': i} for i in video_ids]})

            photo_tokens = await self._upload_photo(session, photos) if photos else []
            if photo_tokens:
                attachments['media'].append({'type': 'photo', 'list': [{'id': i} for i in photo_tokens]})

            topic_id = await self._post_request(session, attachments)

            if story_path and topic_id:
                await self.send_story(
                    path=story_path,
                    link=f'https://ok.ru/group/{self.group_id}/topic/{topic_id}',
                    session=session,
                )

    async def repost(self, link: str) -> None:
        """
        Reposts to the group in OK.ru
        :param link: Link to the publication for reposting in your group
        """
        if not link.startswith('https://ok.ru/'):
            raise ValueError('Invalid OK.ru link')

        self.result = ''

        attachments = {
            'media': [
                {
                    'type': 'link',
                    'url': link
                }
            ]
        }

        async with aiohttp.ClientSession() as session:
            await self._post_request(session, attachments)

    async def send_story(
            self,
            path: str,
            link: str = '',
            session: aiohttp.ClientSession | None = None,
    ) -> None:
        """
        Publishes a photo moment (story) on behalf of the group.
        :param path: Path to the story image
        :param link: Post link like "https://ok.ru/group/123/topic/456"
        :param session: Optional pre-configured aiohttp.ClientSession
        """
        owns_session = session is None
        if owns_session:
            session = aiohttp.ClientSession(trust_env=True, timeout=aiohttp.ClientTimeout(total=300))
        try:
            upload_url, photo_id = await self._get_moment_upload_url(session)
            token = await self._upload_moment_photo(path, upload_url, photo_id, session)
            moment_id = await self._commit_moment(photo_id, token, link, session)
            self._concat_result(f'https://ok.ru/moment/{moment_id}')
        except FileNotFoundError as e:
            self._concat_result(f'Проблема отправки истории в OK.ru: "{path}": {str(e)}')
        except Exception as e:
            self._concat_result(f'Проблема отправки истории в OK.ru: {str(e)}')
        finally:
            if owns_session:
                await session.close()

    async def _get_moment_upload_url(self, session: aiohttp.ClientSession) -> tuple[str, str]:
        """
        Requests a moment upload URL.
        :param session: aiohttp.ClientSession object
        :return: Tuple of (upload_url, photo_id)
        """
        params = {
            'application_key': self.application_key,
            'access_token': self.access_token,
            'method': 'moments.getUploadUrl',
            'type': 'PHOTO',
            'format': 'json'
        }

        async with session.get(self.api_url, params=params) as response:
            result = await response.json()

        if 'error_code' in result:
            raise Exception(f"GetUploadUrl error: {result.get('error_msg', result['error_code'])}")

        upload_url = result.get('upload_url')
        photo_ids = result.get('photo_ids') or []
        if not upload_url or not photo_ids:
            raise Exception('OK.ru не вернул URL загрузки момента')

        return upload_url, photo_ids[0]

    async def _upload_moment_photo(
            self,
            path: str,
            upload_url: str,
            photo_id: str,
            session: aiohttp.ClientSession
    ) -> str:
        """
        Uploads the moment image to upload_url.
        :param path: Path to the moment image
        :param upload_url: URL from moments.getUploadUrl
        :param photo_id: Photo id from moments.getUploadUrl
        :param session: aiohttp.ClientSession object
        :return: Upload token for moments.commit
        """
        mimetype, _ = mimetypes.guess_type(path)
        if mimetype is None:
            mimetype = 'application/octet-stream'

        async with aiofiles.open(path, 'rb') as f:
            photo_bytes = await f.read()

        data = aiohttp.FormData()
        data.add_field(
            'pic1',
            photo_bytes,
            filename=os.path.basename(path),
            content_type=mimetype
        )

        async with session.post(upload_url, data=data) as response:
            # The CDN may answer JSON with a non-JSON Content-Type, so .json() fails.
            raw = await response.text('utf-8')
            try:
                result = json.loads(raw)
            except ValueError:
                raise Exception(f'OK.ru вернул не-JSON ответ загрузки: {raw[:200]}')

        if 'error_code' in result:
            raise Exception(f"Upload error: {result.get('error_msg', result['error_code'])}")

        photo = (result.get('photos') or {}).get(photo_id)
        if not photo or not photo.get('token'):
            raise Exception('OK.ru не вернул токен загруженного момента')

        return photo['token']

    async def _commit_moment(
            self,
            photo_id: str,
            token: str,
            link: str,
            session: aiohttp.ClientSession
    ) -> str:
        """
        Publishes the uploaded photo as a moment on behalf of the group.
        :param photo_id: Photo id from moments.getUploadUrl
        :param token: Upload token
        :param link: Post link attached to the moment (optional)
        :param session: aiohttp.ClientSession object
        :return: Moment id
        """
        blocks = []
        if link:
            blocks.append({'link': {'href': link, 'text': 'Читать'}})

        photos = [
            {
                'blocks': blocks,
                'photo_id': photo_id,
                'token': token
            }
        ]

        params = {
            'application_key': self.application_key,
            'access_token': self.access_token,
            'method': 'moments.commit',
            'photos': json.dumps(photos, ensure_ascii=False),
            'owner_ref': f'group:{self.group_id}',
            'format': 'json'
        }

        async with session.post(self.api_url, data=params) as response:
            result = await response.json()

        if 'error_code' in result:
            raise Exception(f"Commit error: {result.get('error_msg', result['error_code'])}")

        moments = result.get('result') or []
        if not moments:
            raise Exception('OK.ru не вернул результат публикации момента')

        moment = moments[0]
        if moment.get('status') != 'SUCCESS':
            raise Exception(moment.get('error') or 'OK.ru не смог опубликовать момент')

        return moment['id']

    async def _post_request(self, session: aiohttp.ClientSession, attachments=None) -> Optional[str]:
        """
        Makes a request to the server with the given parameters and,
        if successful, writes a link to the new post to a variable self.result
        :param session: aiohttp.ClientSession object
        :param attachments: dict of data
        :return: Id of the published post or None on error
        """
        params = {
            'application_key': self.application_key,
            'access_token': self.access_token,
            'method': 'mediatopic.post',
            'gid': self.group_id,
            'type': 'GROUP_THEME',
            'attachment': json.dumps(attachments) if attachments else None,
            'format': 'json'
        }

        params = {k: v for k, v in params.items() if v is not None}

        try:
            async with session.post(self.api_url, data=params) as response:
                result = await response.text('utf-8')
                if 'error_code' in result:
                    error_msg = json.loads(result)['error_msg']
                    raise Exception(error_msg)

                try:
                    parsed = json.loads(result)
                except ValueError:
                    parsed = None
                if isinstance(parsed, dict):
                    topic_id = str(parsed.get('topic_id') or parsed.get('id') or '')
                else:
                    topic_id = result.replace('"', '')
                if not topic_id:
                    raise Exception('OK.ru не вернул id публикации')

                self._concat_result(f'https://ok.ru/group/{self.group_id}/topic/{topic_id}')
                return topic_id
        except Exception as e:
            exception_text = f"Проблема отправки статьи в OK.ru: {str(e)}"
            print(exception_text)
            self._concat_result(exception_text)
            return None

    async def _upload_photo(self, session: aiohttp.ClientSession, photo_paths: List[str]) -> Optional[List[str]]:
        """
        Async upload photos through API OK.ru
        :param session: aiohttp.ClientSession object
        :param photo_paths: List of photo paths
        :return: List of tokens of successfully uploaded photos
        """
        if not photo_paths:
            return None

        try:
            params = {
                'application_key': self.application_key,
                'access_token': self.access_token,
                'method': 'photosV2.getUploadUrl',
                'count': len(photo_paths),
                'gid': self.group_id
            }

            async with session.get(self.api_url, params=params) as resp:
                result = await resp.json()
                if 'error_code' in result:
                    raise Exception(f"GetUploadUrl error: {result['error_msg']}")

                upload_url = result['upload_url']
                photo_ids = result['photo_ids']

            data = aiohttp.FormData()
            for idx, path in enumerate(photo_paths, start=1):
                async with aiofiles.open(path, 'rb') as f:
                    mimetype, _ = mimetypes.guess_type(path)
                    if mimetype is None:
                        mimetype = 'application/octet-stream'

                    data.add_field(
                        f"pic{idx}",
                        await f.read(),
                        filename=os.path.basename(path),
                        content_type=mimetype
                    )

            async with session.post(upload_url, data=data) as up:
                photo_res = await up.text('utf-8')
                photo_res = json.loads(photo_res)['photos']

            tokens = []
            for pid in photo_ids:
                tokens.append(photo_res[pid]['token'])

            return tokens

        except Exception as e:
            exception_text = f'Проблема отправки фото в OK.ru: {str(e)}'
            print(exception_text)
            self._concat_result(exception_text)

            return None

    async def _upload_video(self, session: aiohttp.ClientSession, video_path: str, video_name: str) -> Optional[str]:
        """
        Upload 1 video to OK.ru and return video ID
        :param session: aiohttp.ClientSession object
        :param video_path: Path to video
        :param video_name: Name of video (optional)
        :return: ID of successfully uploaded video
        """
        params = {
            'application_key': self.application_key,
            'access_token': self.access_token,
            'method': 'video.getUploadUrl',
            'gid': self.group_id,
            'file_size': 0,
            'file_name': video_name if video_name else 'Видео',
            'post_form': 'True'
        }

        try:
            async with session.get(self.api_url, params=params) as response:
                upload_data = await response.json()
                if 'error_code' in upload_data:
                    raise Exception(f"Error getting video upload URL: {upload_data['error_msg']}")

                upload_url = upload_data['upload_url']
                video_id = upload_data['video_id']

            with open(video_path, 'rb') as file:
                files = {'video': file}
                async with session.post(upload_url, data=files) as upload_response:
                    await upload_response.text('utf-8')

            return video_id

        except Exception as e:
            exception_text = f"Проблема отправки видео в OK.ru: {str(e)}"
            self._concat_result(exception_text)

            return None

    def _concat_result(self, text: str) -> None:
        """If result is not empty, appends new line symbol to the value, otherwise just appends the value to result"""
        if self.result:
            self.result += '\n'
        elif self.result is None:
            self.result = ''
        self.result += text
