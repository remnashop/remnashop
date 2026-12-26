from typing import Any

from aiogram_dialog import DialogManager
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject
from fluentogram import TranslatorHub

from app.core.config import AppConfig
from app.core.constants import USER_KEY
from app.modules.settings import GetCabinetAuthSettingsUseCase
from app.modules.users import UserDto
from app.telegram.dialogs.rendering import label_with_icon, render_window_text
from app.telegram.i18n import get_translator
from app.telegram.routers.link_email.handlers import EMAIL_KEY


@inject
async def input_getter(
    dialog_manager: DialogManager, i18n: FromDishka[TranslatorHub], **kwargs: Any
) -> dict[str, Any]:
    user: UserDto = dialog_manager.middleware_data[USER_KEY]
    runner = get_translator(i18n, user)
    return {
        "window_text": render_window_text(runner, "msg-link-email-input"),
        "back_text": label_with_icon(runner, "btn-back.general"),
    }


@inject
async def code_getter(
    dialog_manager: DialogManager, i18n: FromDishka[TranslatorHub], **kwargs: Any
) -> dict[str, Any]:
    user: UserDto = dialog_manager.middleware_data[USER_KEY]
    runner = get_translator(i18n, user)
    return {
        "window_text": render_window_text(
            runner, "msg-link-email-code", email=dialog_manager.dialog_data.get(EMAIL_KEY, "")
        ),
        "change_text": label_with_icon(runner, "btn-link-email.change"),
    }


@inject
async def taken_getter(
    dialog_manager: DialogManager,
    config: FromDishka[AppConfig],
    get_cabinet_auth_settings: FromDishka[GetCabinetAuthSettingsUseCase],
    i18n: FromDishka[TranslatorHub],
    **kwargs: Any,
) -> dict[str, Any]:
    user: UserDto = dialog_manager.middleware_data[USER_KEY]
    runner = get_translator(i18n, user)
    # a Mini App signs in by initData only, and opens over HTTPS only
    web_app = (
        await get_cabinet_auth_settings.system()
    ).telegram_enabled and config.cabinet.url.startswith("https://")
    return {
        "window_text": render_window_text(
            runner, "msg-link-email-taken", email=dialog_manager.dialog_data.get(EMAIL_KEY, "")
        ),
        "cabinet_text": label_with_icon(runner, "btn-link-email.cabinet"),
        "cabinet_url": config.cabinet.url,
        "is_web_app": web_app,
        "is_link": not web_app,
        "change_text": label_with_icon(runner, "btn-link-email.change"),
    }
