from aiogram.enums import ParseMode
from aiogram_dialog import Dialog, Window
from aiogram_dialog.widgets.input import MessageInput
from aiogram_dialog.widgets.kbd import Cancel, SwitchTo, Url, WebApp
from aiogram_dialog.widgets.text import Format

from app.telegram.dialogs.rendering import LabelIcon
from app.telegram.routers.link_email.getters import code_getter, input_getter, taken_getter
from app.telegram.routers.link_email.handlers import on_code_input, on_email_input
from app.telegram.states import LinkEmail

email_input = Window(
    Format("{window_text}"),
    MessageInput(on_email_input),
    Cancel(Format("{back_text}"), style=LabelIcon("back_text"), id="back"),
    parse_mode=ParseMode.HTML,
    state=LinkEmail.INPUT,
    getter=input_getter,
)

code_input = Window(
    Format("{window_text}"),
    MessageInput(on_code_input),
    SwitchTo(
        Format("{change_text}"),
        style=LabelIcon("change_text"),
        id="change",
        state=LinkEmail.INPUT,
    ),
    parse_mode=ParseMode.HTML,
    state=LinkEmail.CODE,
    getter=code_getter,
)

taken = Window(
    Format("{window_text}"),
    WebApp(
        Format("{cabinet_text}"),
        Format("{cabinet_url}"),
        style=LabelIcon("cabinet_text"),
        when="is_web_app",
    ),
    Url(
        Format("{cabinet_text}"),
        Format("{cabinet_url}"),
        style=LabelIcon("cabinet_text"),
        when="is_link",
    ),
    SwitchTo(
        Format("{change_text}"),
        style=LabelIcon("change_text"),
        id="change",
        state=LinkEmail.INPUT,
    ),
    parse_mode=ParseMode.HTML,
    state=LinkEmail.TAKEN,
    getter=taken_getter,
)

router = Dialog(email_input, code_input, taken)
