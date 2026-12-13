# This Python file uses the following encoding: utf-8
import sys
import json
import re

from PySide6 import QtGui
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMainWindow, QFileDialog, QMessageBox
from PySide6.QtCore import Qt, QDateTime
from qasync import QEventLoop, asyncSlot
import pyperclip
from aiogram.utils.token import TokenValidationError

# Important:
# You need to run the following command to generate the ui_form.py file
#     pyside6-uic form.ui -o ui_form.py, or
#     pyside2-uic form.ui -o ui_form.py
from uis.ui_form import Ui_MainWindow

from sender.social_media_poster import SocialMediaPoster, FileValidationError
from repost_window import RepostWindow


class MainWindow(QMainWindow, Ui_MainWindow):
    def __init__(self):
        super(MainWindow, self).__init__()
        self.poster = None
        self.files = None
        self.repost_dialog = None

        self.tg_check = True
        self.max_check = True
        # Desired story state, kept while the matching network is unselected or a post is delayed.
        self.vk_story_check = False
        self.ok_story_check = False

        self.create_tg = False
        self.create_vk = False
        self.create_ok = False
        self.create_max = False

        self.configure(settings_path='settings/settings.json')

    def configure(self, settings_path):
        self.setupUi(self)
        app_icon = QIcon('icon256.png')
        self.setWindowIcon(app_icon)
        self.setAcceptDrops(True)

        # Moves window to the center of the screen
        qr = self.frameGeometry()
        cp = QtGui.QGuiApplication.primaryScreen().availableGeometry().center()
        qr.moveCenter(cp)
        self.move(qr.topLeft())

        with open(settings_path, encoding='utf_8_sig') as f:
            try:
                smp_settings = json.load(f)
            except json.decoder.JSONDecodeError:
                smp_settings = None

        if smp_settings:
            self.create_tg = 'telegram' in smp_settings and all((
                'bot_token' in smp_settings['telegram'] and smp_settings['telegram']['bot_token'],
                'chat_id' in smp_settings['telegram'],
                'group_name' in smp_settings['telegram']))

            self.create_vk = 'vk' in smp_settings and all((
                'token' in smp_settings['vk'],
                'group_id' in smp_settings['vk']))

            self.create_ok = 'ok' in smp_settings and all((
                'access_token' in smp_settings['ok'],
                'application_key' in smp_settings['ok'],
                'application_secret_key' in smp_settings['ok'],
                'group_id' in smp_settings['ok']))

            self.create_max = 'max' in smp_settings and all((
                'token' in smp_settings['max'],
                'chat_id' in smp_settings['max']))

        try:
            self.poster = SocialMediaPoster(
                telegram=self.create_tg, vk=self.create_vk, ok=self.create_ok,
                max_msgr=self.create_max, settings=smp_settings
            )
        except TokenValidationError:
            self.create_tg = False
            self.poster = SocialMediaPoster(
                telegram=self.create_tg, vk=self.create_vk, ok=self.create_ok,
                max_msgr=self.create_max, settings=smp_settings
            )
        if not self.create_tg:
            self.telegram_checkbox.setEnabled(False)
            self.telegram_checkbox.setChecked(False)
            tg_font = self.telegram_checkbox.font()
            tg_font.setStrikeOut(True)
            self.telegram_checkbox.setFont(tg_font)

            self.tg_check = False
        if not self.create_vk:
            self.vk_checkbox.setEnabled(False)
            self.vk_checkbox.setChecked(False)

            self.vk_stories_checkbox.setEnabled(False)
            self.vk_stories_checkbox.setChecked(False)

            vk_font = self.vk_checkbox.font()
            vk_font.setStrikeOut(True)
            self.vk_checkbox.setFont(vk_font)
            self.vk_stories_checkbox.setFont(vk_font)
        if not self.create_ok:
            self.ok_checkbox.setEnabled(False)
            self.ok_checkbox.setChecked(False)

            self.ok_stories_checkbox.setEnabled(False)
            self.ok_stories_checkbox.setChecked(False)

            ok_font = self.ok_checkbox.font()
            ok_font.setStrikeOut(True)
            self.ok_checkbox.setFont(ok_font)
            self.ok_stories_checkbox.setFont(ok_font)
        if not self.create_max:
            self.max_checkbox.setEnabled(False)
            self.max_checkbox.setChecked(False)
            max_font = self.max_checkbox.font()
            max_font.setStrikeOut(True)
            self.max_checkbox.setFont(max_font)

            self.max_check = False

        if not self.create_vk and not self.create_ok:
            self.make_repost_button.setEnabled(False)

            if not self.create_tg and not self.create_max:
                self.send_button.setEnabled(False)

        self.images_file_dialog.clicked.connect(self.open_file_dialog)
        self.send_button.clicked.connect(self.send_to_social_media)
        self.clear_all_button.clicked.connect(self.clear_all)
        self.remember_links_button.clicked.connect(self.view_results)
        self.about.triggered.connect(self.about_window)
        self.format_text_button.clicked.connect(self.format_text)

        if self.make_repost_button.isEnabled():
            self.repost_dialog = RepostWindow(parent=self)
            self.make_repost_button.clicked.connect(self.show_repost_dialog)

        self.delete_file_button.clicked.connect(self.remove_file)
        self.delete_file_button.setEnabled(False)

        self.file_listWidget.itemSelectionChanged.connect(self.update_file_buttons_state)
        self.file_order_up.setEnabled(False)
        self.file_order_up.clicked.connect(self.move_file_up)
        self.file_order_down.setEnabled(False)
        self.file_order_down.clicked.connect(self.move_file_down)

        self.delayed_time.setDateTime(QDateTime.currentDateTime())
        self.delayed_time.setEnabled(False)
        self.delayed_post_check.clicked.connect(self.delayed_date_state_changed)

        self.stories_all_checkbox.clicked.connect(self.stories_all_state_changed)
        self.vk_stories_checkbox.clicked.connect(self.stories_checkbox_state_changed)
        self.ok_stories_checkbox.clicked.connect(self.stories_checkbox_state_changed)
        self.vk_checkbox.toggled.connect(self.stories_availability_changed)
        self.ok_checkbox.toggled.connect(self.stories_availability_changed)

        self.files = list()

        self.update_stories_availability()

    @asyncSlot()
    async def send_to_social_media(self) -> None:
        title = self.article_title.text().strip()
        text = self.article_text.toPlainText().strip()
        files = self.files.copy()
        delayed_post_date = self.get_timestamp() if self.delayed_post_check.isChecked() else None

        if title == '' and text == '' and files == []:
            await self.error_window('Минимум одно поле должно быть заполнено!')
            return

        if self.delayed_post_check.isChecked() and QDateTime.currentDateTime() > self.delayed_time.dateTime():
            await self.error_window('Заданное время меньше чем настоящее!')
            return

        self.send_button.setEnabled(False)
        self.send_button.setText('Отправляю...')

        to_telegram = self.telegram_checkbox.isChecked() if not self.delayed_post_check.isChecked() else False
        to_vk = self.vk_checkbox.isChecked()
        to_ok = self.ok_checkbox.isChecked()
        to_max = self.max_checkbox.isChecked() if not self.delayed_post_check.isChecked() else False

        vk_stories = self.vk_stories_checkbox.isEnabled() and self.vk_stories_checkbox.isChecked()
        ok_stories = self.ok_stories_checkbox.isEnabled() and self.ok_stories_checkbox.isChecked()

        try:
            await self.poster.send_article(
                telegram=to_telegram, vk=to_vk, ok=to_ok, max_msgr=to_max,
                title=title, text=text, files=files,
                date=delayed_post_date, send_story_vk=vk_stories, send_story_ok=ok_stories
            )
        except FileValidationError as e:
            await self.error_window(str(e))
            self.send_button.setEnabled(True)
            self.send_button.setText('Отправить')
            return

        await self.view_results(header='Результат отправки')

        self.send_button.setEnabled(True)
        self.send_button.setText('Отправить')

    @asyncSlot()
    async def view_results(self, header=None, parent=None) -> None:
        header = 'Спокуха, всё под контролем' if header is None else header
        results = self.get_results()

        result_dlg = QMessageBox(parent) if parent else QMessageBox(self)
        if any(results):
            result_dlg.setWindowTitle(header)
            result_dlg.setText('\n'.join(results))
        else:
            result_dlg.setWindowTitle(header + ' (наверное?)')
            result_dlg.setText('Ссылки, как истинные мудрецы, предпочитают оставаться в тени, '
                               'чтобы не подвергаться искажениям и неверным интерпретациям. (ง ͠ಥ_ಥ)ง')
        copy_button = result_dlg.addButton('Копировать результаты', QMessageBox.ActionRole)
        result_dlg.addButton('Закрыть', QMessageBox.RejectRole)
        copy_button.clicked.connect(self.copy_results)
        copy_button.setDefault(True)
        result_dlg.setIcon(QMessageBox.Information)
        result_dlg.exec()

    @asyncSlot()
    async def copy_results(self) -> None:
        if any(results := self.get_results()):
            result = '\n'.join(results)
            pyperclip.copy(result)
        else:
            await self.error_window('Нет данных для копирования')

    @asyncSlot()
    async def show_repost_dialog(self):
        self.repost_dialog.show()

    def get_results(self) -> list:
        results = []
        if hasattr(self.poster, 'tg') and self.poster.tg.result:
            results.append(self.poster.tg.result)
        if hasattr(self.poster, 'vk') and self.poster.vk.result:
            results.append(self.poster.vk.result)
        if hasattr(self.poster, 'ok') and self.poster.ok.result:
            results.append(self.poster.ok.result)
        if hasattr(self.poster, 'max_msgr') and self.poster.max_msgr.result:
            results.append(self.poster.max_msgr.result)

        return results

    def open_file_dialog(self) -> None:
        file_dialog = QFileDialog()
        file_dialog.setFileMode(QFileDialog.ExistingFiles)
        file_dialog.setNameFilter("Медиа (*.png *.jpg *.jpeg *.mp4 *.avi *.3gp)")

        if file_dialog.exec():
            filenames = file_dialog.selectedFiles()
            self.update_img_paths(filenames)

    def dragEnterEvent(self, event: QtGui.QDragMoveEvent) -> None:
        if event.mimeData().hasUrls():
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QtGui.QDragMoveEvent) -> None:
        if event.mimeData().hasUrls():
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event: QtGui.QDragMoveEvent) -> None:
        if event.mimeData().hasUrls():
            event.setDropAction(Qt.CopyAction)
            filenames = [url.toLocalFile() for url in event.mimeData().urls()]
            self.update_img_paths(filenames)
            event.accept()
        else:
            event.ignore()

    def update_img_paths(self, filenames: list) -> None:
        # For the uniqueness of uploaded files
        [self.files.append(i) for i in filenames if i not in self.files]
        self.files.sort()

        self.file_listWidget.clear()
        self.file_listWidget.addItems(self.files)

    def remove_file(self) -> None:
        selected_item = self.file_listWidget.currentItem()
        if selected_item:
            self.file_listWidget.takeItem(self.file_listWidget.row(selected_item))
            self.files.remove(selected_item.text())

    def update_file_buttons_state(self) -> None:
        is_selected_items = len(self.file_listWidget.selectedItems()) > 0
        self.delete_file_button.setEnabled(is_selected_items)
        self.file_order_up.setEnabled(is_selected_items)
        self.file_order_down.setEnabled(is_selected_items)

    def move_file_up(self) -> None:
        current_row = self.file_listWidget.currentRow()
        if current_row > 0:
            current_item = self.file_listWidget.takeItem(current_row)
            self.file_listWidget.insertItem(current_row - 1, current_item)
            self.file_listWidget.setCurrentRow(current_row - 1)
            self.files.insert(current_row - 1, self.files.pop(current_row))

    def move_file_down(self) -> None:
        current_row = self.file_listWidget.currentRow()
        if current_row < self.file_listWidget.count() - 1:
            current_item = self.file_listWidget.takeItem(current_row)
            self.file_listWidget.insertItem(current_row + 1, current_item)
            self.file_listWidget.setCurrentRow(current_row + 1)
            self.files.insert(current_row + 1, self.files.pop(current_row))

    def delayed_date_state_changed(self) -> None:
        delayed = self.delayed_post_check.isChecked()
        self.delayed_time.setEnabled(delayed)

        tg_check = self.telegram_checkbox.isChecked()
        max_check = self.max_checkbox.isChecked()

        if delayed:
            self.tg_check = tg_check
            self.max_check = max_check
            # Only enabled stories reflect a real choice; a disabled one already holds the wish.
            if self.vk_stories_checkbox.isEnabled():
                self.vk_story_check = self.vk_stories_checkbox.isChecked()
            if self.ok_stories_checkbox.isEnabled():
                self.ok_story_check = self.ok_stories_checkbox.isChecked()

        if self.create_tg:
            self.telegram_checkbox.setEnabled(not delayed)
            self.telegram_checkbox.setChecked(False if delayed else self.tg_check)
        if self.create_max:
            self.max_checkbox.setEnabled(not delayed)
            self.max_checkbox.setChecked(False if delayed else self.max_check)

        self.update_stories_availability()

    def update_stories_availability(self) -> None:
        """Enable VK/OK stories by network selection; stories need the network's post."""
        delayed = self.delayed_post_check.isChecked()

        vk_enabled = self.create_vk and self.vk_checkbox.isChecked() and not delayed
        ok_enabled = self.create_ok and self.ok_checkbox.isChecked() and not delayed

        if vk_enabled:
            self.vk_stories_checkbox.setEnabled(True)
            self.vk_stories_checkbox.setChecked(self.vk_story_check)
        elif self.vk_stories_checkbox.isEnabled() and self.vk_stories_checkbox.isChecked():
            self.vk_story_check = True
            self.vk_stories_checkbox.setEnabled(False)
            self.vk_stories_checkbox.setChecked(False)
        else:
            self.vk_stories_checkbox.setEnabled(False)
            self.vk_stories_checkbox.setChecked(False)

        if ok_enabled:
            self.ok_stories_checkbox.setEnabled(True)
            self.ok_stories_checkbox.setChecked(self.ok_story_check)
        elif self.ok_stories_checkbox.isEnabled() and self.ok_stories_checkbox.isChecked():
            self.ok_story_check = True
            self.ok_stories_checkbox.setEnabled(False)
            self.ok_stories_checkbox.setChecked(False)
        else:
            self.ok_stories_checkbox.setEnabled(False)
            self.ok_stories_checkbox.setChecked(False)

        all_enabled = vk_enabled and ok_enabled
        self.stories_all_checkbox.setEnabled(all_enabled)
        self.stories_all_checkbox.setChecked(
            all_enabled and self.vk_stories_checkbox.isChecked() and self.ok_stories_checkbox.isChecked()
        )

    def stories_availability_changed(self) -> None:
        if self.vk_stories_checkbox.isEnabled():
            self.vk_story_check = self.vk_stories_checkbox.isChecked()
        if self.ok_stories_checkbox.isEnabled():
            self.ok_story_check = self.ok_stories_checkbox.isChecked()
        self.update_stories_availability()

    def stories_all_state_changed(self) -> None:
        send_stories = self.stories_all_checkbox.isChecked()
        if self.vk_stories_checkbox.isEnabled():
            self.vk_stories_checkbox.setChecked(send_stories)
            self.vk_story_check = send_stories
        if self.ok_stories_checkbox.isEnabled():
            self.ok_stories_checkbox.setChecked(send_stories)
            self.ok_story_check = send_stories
        self.update_stories_availability()

    def stories_checkbox_state_changed(self) -> None:
        if self.vk_stories_checkbox.isEnabled():
            self.vk_story_check = self.vk_stories_checkbox.isChecked()
        if self.ok_stories_checkbox.isEnabled():
            self.ok_story_check = self.ok_stories_checkbox.isChecked()
        self.update_stories_availability()

    def get_timestamp(self) -> float:
        return self.delayed_time.dateTime().toPython().timestamp()

    @asyncSlot()
    async def about_window(self) -> None:
        about_dlg = QMessageBox(self)
        about_dlg.setWindowTitle('Об авторе')
        about_dlg.setText('Разработчик: Косицин Илья\n'
                          'Специально для газеты \"ПРИЗЫВ\"\n'
                          '2023 год')
        about_dlg.addButton('Мне очень интересно, правда', QMessageBox.RejectRole)
        about_dlg.setIcon(QMessageBox.Information)
        about_dlg.exec()

    @asyncSlot()
    async def error_window(self, text='Неизвестная ошибка', parent=None):
        about_dlg = QMessageBox(parent) if parent else QMessageBox(self)
        about_dlg.setWindowTitle('Ошибка')
        about_dlg.setText(text)
        about_dlg.addButton('Прости, программочка!!', QMessageBox.RejectRole)
        about_dlg.setIcon(QMessageBox.Critical)
        about_dlg.exec()

    def format_text(self) -> None:
        many_spaces_pattern = re.compile(r' {2,}|\t+')  # 2 and more whitespaces or one and more tabs

        def replace_hyphen(match: re.Match) -> str:
            before, after = match.group(1), match.group(2)
            if not before and not after:
                return match.group(0)  # "кто-то", "10-20" keep the hyphen
            text = match.string
            at_line_start = match.start() == 0 or text[match.start() - 1] == '\n'
            return '— ' if at_line_start else ' — '

        hyphen_pattern = re.compile(r'([ \t]*)-([ \t]*)')
        formatted_text = re.sub(many_spaces_pattern, ' ', self.article_text.toPlainText().strip())
        formatted_text = re.sub(hyphen_pattern, replace_hyphen, formatted_text)  # spaced hyphen to em dash
        formatted_text = re.sub(r'^\s+', '', formatted_text, flags=re.MULTILINE)  # spaces after newline
        formatted_text = re.sub(r'\s+\n', '\n', formatted_text)  # spaces before newline
        formatted_text = re.sub(r'\n+', '\n\n', formatted_text)  # newlines(1 or more) to double newlines
        self.article_text.setPlainText(formatted_text)
        title = re.sub(many_spaces_pattern, ' ', self.article_title.text().strip())
        self.article_title.setText(re.sub(hyphen_pattern, replace_hyphen, title))

    def clear_all(self) -> None:
        self.article_text.setPlainText('')
        self.article_title.setText('')
        self.file_listWidget.clear()
        self.files.clear()


def main():
    app = QApplication(sys.argv)
    loop = QEventLoop(app)

    widget = MainWindow()
    widget.show()

    with loop:
        loop.run_forever()


if __name__ == "__main__":
    main()
