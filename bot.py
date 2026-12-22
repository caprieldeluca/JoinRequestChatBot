import asyncio
import datetime
import html
import json
import logging
import os
import sys
import traceback
import yaml
from pathlib import Path

from telegram import (
    Bot,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    ReplyParameters,
    Update,
)
from telegram.error import (
    BadRequest,
    ChatMigrated,
    Forbidden,
    NetworkError,
    RetryAfter,
)
from telegram.ext import (
    ApplicationBuilder,
    ContextTypes,
    ChatJoinRequestHandler,
    Defaults,
    filters,
    MessageHandler,
    CallbackQueryHandler,
    PicklePersistence,
    CommandHandler,
    Application,
    JobQueue,
)
from telegram.helpers import mention_html
from telegram.constants import ChatMemberStatus
from typing import List

logger = logging.getLogger(__name__)
logging.getLogger('httpx').setLevel(logging.WARNING)
logging.getLogger('httpcore').setLevel(logging.WARNING)
logging.getLogger('apscheduler').setLevel(logging.WARNING)

# Environment variables names.
ENV_TOKEN = "TOKEN"
ENV_CUSTOM_CONFIG = "CUSTOM_CONFIG_PATH"

# Hardcoded (next to this file) default config path (required).
DEFAULT_CONFIG = Path(__file__).resolve().parent / "config.yaml"


def setup_logging(log_path: str | None = None, level: int = logging.INFO) -> None:
    """
    Configures logging system.

    A minimal console-handler logger can be configured to startup.
    If `log_path` is provided, a file-handler is also configured.
    """
    formatter = logging.Formatter(
        fmt="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    # Console handler.
    if not root_logger.handlers:
        console_handler = logging.StreamHandler(sys.stderr)
        console_handler.setLevel(logging.WARNING)
        console_handler.setFormatter(formatter)
        root_logger.addHandler(console_handler)

    # File handler.
    if log_path:
        file_handler = logging.FileHandler(log_path, encoding="utf-8")
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        root_logger.addHandler(file_handler)


def load_configs(env_token: str, env_custom_config: str) -> tuple[str, dict]:
    """
    Loads the Bot token and configuration variables.

    Mandatory default configuration values are loaded from 'config.yaml'
        (must be located in the same directory as 'bot.py'). These must be
        overridden by a custom YAML file specified via the 'CUSTOM_CONFIG_PATH'
        environment variable.

    Valid values to `dev_chat_id`, `main_group_id` and `approve_group_id`
        variables must be defined for the bot to function.

    Custom keys not present in the default configuration are ignored.

    Returns:
        tuple[str, dict]:
            - Token (str) retrieved from the 'TOKEN' environment variable.
            - Configuration (dict) containing merged default and custom values.

    Raises:
        ValueError: If 'TOKEN' environment variable is missing.
        RuntimeError: If configuration files are missing, inaccessible,
            or contain invalid YAML syntax.
    """
    # Errors here cause the script to stop.

    # Token.
    token = os.getenv(env_token)
    if not token:
        raise ValueError(f"Environment variable not found: '{env_token}'")

    # Default config.
    try:
        with open(DEFAULT_CONFIG, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)
    except FileNotFoundError:
        raise RuntimeError(f"Default config not found: '{DEFAULT_CONFIG}'")
    except PermissionError:
        raise RuntimeError(f"Default config permission error: '{DEFAULT_CONFIG}'")
    except yaml.YAMLError as e:
        raise RuntimeError(f"Invalid YAML in default config: {e}")

    # Custom config.
    custom_config = {}
    custom_config_path = os.getenv(ENV_CUSTOM_CONFIG)
    just_defaults_msg = "Using defaults, IDs could be wrong."
    if custom_config_path:
        try:
            with open(custom_config_path, 'r', encoding='utf-8') as f:
                custom_config = yaml.safe_load(f) or {} # Empty custom config.
        except FileNotFoundError:
            warn_msg = "Custom config not found: %s. " + just_defaults_msg
            logger.warning(warn_msg, custom_config_path)
        except PermissionError:
            warn_msg = "Custom config permission error: %s. " + just_defaults_msg
            logger.warning(warn_msg, custom_config_path)
        except yaml.YAMLError as e:
            warn_msg = "Invalid YAML in custom config: %s. " + just_defaults_msg
            logger.warning(warn_msg, custom_config_path)
        if not custom_config:
            warn_msg = "Empty custom config: %s. " + just_defaults_msg
            logger.warning(warn_msg, custom_config_path)

        def _apply_overrides(base, overrides):
            """Helper recursive function to override config options."""
            for key, value in overrides.items():
                if key in base:
                    if isinstance(value, dict) and isinstance(base[key], dict):
                        _apply_overrides(base[key], value)
                    elif value is not None:
                        base[key] = value
                    else:
                        warn_msg = "Configuration key '%s' has no value in custom config. Ignored."
                        logger.warning(warn_msg, key)
                else:
                    warn_msg = "New variable name found in custom config: '%s'. Ignored."
                    logger.warning(warn_msg, key)
        _apply_overrides(config, custom_config)
    else:
        warn_msg = "Environment variable not found: '%s'. " + just_defaults_msg
        logger.warning(warn_msg, env_custom_config)

    return token, config


async def message_to_dev(message: str, bot: Bot) -> None:
    """
    Sends a message to dev chat.

    Message will be HTML escaped, chunked and sent as preformatted text.
    Message will be truncated with informative text if more than two chunks
        are attemped to be sent.
    """
    escaped_msg = html.escape(message)
    maxlen = 4000
    for i, offset in enumerate(range(0, len(message), maxlen)):
        if i == 2:
            text = (
                "<p>More than two chunks were attempted to be sent...<br>"
                "Intentionally truncated.</p>"
            )
            await bot.send_message(
                chat_id=config["dev_chat_id"],
                text=text
            )
            break

        chunk = message[offset:offset + maxlen]
        formatted_chunk = f"<pre>{chunk}</pre>"

        await bot.send_message(
            chat_id=config["dev_chat_id"],
            text=formatted_chunk,
        )


async def log_warning(
    warn_message: str,
    context: ContextTypes.DEFAULT_TYPE,
    update: Update | None = None,
    ) -> None:
    """
    Logs a warning and sends a message to dev chat.

    If `update` is defined, its contents will be included.
    """
    if update is not None:
        update_str = update.to_dict() if isinstance(update, Update) else str(update)
        warn_message += f"\nupdate = {json.dumps(update_str, indent=2, ensure_ascii=False)}"

    # Log and send to dev chat.
    warn_string = "".join(warn_message)
    logger.warning(msg=warn_string)
    await message_to_dev(warn_string, context.bot)


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Logs any unhandled error in the bot.

    Callback function of `application.add_error_handlerLog`.
    Log the error and send a message to dev chat.
    """
    # Log the error before we do anything else, so we can see it even if something breaks.
    logger.error(msg="Exception while handling an update:", exc_info=context.error)


    is_network_error = isinstance(context.error, NetworkError)
    if is_network_error:
        tb_list = ["NetworkError traceback ignored."]
    else:
        # `traceback.format_exception` returns the usual python message about an exception.
        # As a list of strings. Join them together.
        tb_list = traceback.format_exception(
            None, context.error, context.error.__traceback__
        )
    tb_string = "".join(tb_list)

    # Build the message with some markup and additional information about what happened.
    update_str = update.to_dict() if isinstance(update, Update) else str(update)
    message = (
        f"An exception was raised while handling an update\n"
        f"update = {html.escape(json.dumps(update_str, indent=2, ensure_ascii=False))}\n\n"
        f"context.chat_data = {html.escape(str(context.chat_data))}\n\n"
        f"context.user_data = {html.escape(str(context.user_data))}\n\n"
        f"{html.escape(tb_string)}"
    )
    # Send to dev chat.
    try:
        await message_to_dev(message, context.bot)
    except Exception as e:
        # Take a few seconds and try again.
        await asyncio.sleep(10)
        message += f"\n\n This is a second try of message to dev.\nFirst failed with: {e}"
        await message_to_dev(message, context.bot)


def create_buttons(user_id: int) -> InlineKeyboardMarkup:
    """Creates keyboard markup buttons with callback data."""
    buttons = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    config["approve_bttn_msg"],
                    callback_data=f"y_{user_id}",
                ),
                InlineKeyboardButton(
                    config["decline_bttn_msg"],
                    callback_data=f"n_{user_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    config["ban_bttn_msg"],
                    callback_data=f"b_{user_id}",
                ),
            ],
        ]
    )
    return buttons


async def update_job(context: ContextTypes.DEFAULT_TYPE, job_name: str):
    """
    Updates the datetime trigger of a scheduled job.

    Params:
        job_queue: The queue of scheduled jobs.
        job_name: Name of the job to update. It is str(user_id).

    Returns:
        datetime.datetime: UTC datetime of the updated job trigger.
    """
    # Updates datetime to `expiration_minutes` from now
    delta = datetime.timedelta(minutes=config["expiration_minutes"])
    d = datetime.datetime.now(datetime.UTC) + delta

    try:
        job = context.job_queue.get_jobs_by_name(job_name)[0]
        job.job.reschedule("date", run_date=d)
    except IndexError:
        # No previous job for that name. Must never happen.
        # Log a warning and create one.
        warn_message = (
            "\nTrying to update inexistent reject job. Creating a new one.",
            f"\n{job_name = }",
        )
        await log_warning(warn_message, context)
        context.job_queue.run_once(
            reject_job,
            when=d,
            user_id=int(job_name),
            name=job_name
        )

    return d


async def reject_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Scheduled job. Declines a join request by expiration.

    Informs the user about their expiration.
    Calls to finish the user in approve group and bot data.
    """
    user_id = context.job.user_id

    decline_success = False
    warn_decline_fail = (
        "Decline by expiration failed.",
    )
    try:
        await context.bot.decline_chat_join_request(
            chat_id=config['main_group_id'],
            user_id=user_id
        )
        decline_success = True
    except Forbidden:
        # The account got deleted.
        warn_message = warn_decline_fail + (
            "\nUser account got deleted.",
            f"\n{user_id = }",
        )
        await log_warning(warn_message, context)
    except BadRequest as e:
        if e.message == "Hide_requester_missing":
            # Join request not found in main group.
            warn_message = warn_decline_fail + (
                "\nJoin request not found in main group.",
                f"\n{user_id = }",
                f"\n{config["main_group_id"] = }",
            )
            await log_warning(warn_message, context)
        elif e.message == "Chat not found":
            # Bot is not a main group participant.
            warn_message = warn_decline_fail + (
                "\nBot is not a main group participant.",
                f"\n{config["main_group_id"] = }",
            )
            await log_warning(warn_message, context)
        else:
            raise

    # Inform the user.
    blocked = False
    if decline_success:
        warn_inform_fail = (
            "Inform user about their expiration failed.",
            "\nCleaning user anyway.",
            f"\n{user_id = }",
        )
        try:
            await context.bot.send_message(
                chat_id=user_id,
                text=config["expired_msg"]
            )
        except Forbidden:
            # If somebody blocks me.
            blocked = True
            warn_message = warn_inform_fail + (
                "\nBot blocked by 'Forbidden' error.",
            )
            # TODO: Implement a debug mode.
            # await log_warning(warn_message, context)
        except BadRequest as e:
            if e.message == "Chat not found":
                # Exotic "bot blocked" state I think.
                blocked = True
                warn_message = warn_inform_fail + (
                    "\nBot blocked by 'Chat not found' error.",
                )
                # TODO: Implement a debug mode.
                # await log_warning(warn_message, context)
            else:
                raise

    # Finish the user.
    message_id = context.bot_data["last_message_to_user"][user_id]
    mention = context.bot_data["user_mentions"][user_id]
    text = f"{mention}, join request expired."
    if not decline_success:
        text += "\nThe join request was already handled by someone else."
    if blocked:
        text += "\nBot seems to be blocked by the user."
    await finish_user(
        context,
        text,
        config["approve_group_id"],
        user_id,
        message_id,
    )


async def join_request(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Manages join requests.

    Callback function for `telegram.ext.ChatJoinRequestHandler`.
    Only main group join requests are processed.
    """
    if update.chat_join_request.chat.id != config["main_group_id"]:
        # Join request received from other group than the main one.
        warn_message = (
            "Join request received from other group than the main one."
            f"\n{config["main_group_id"] = }"
        )
        await log_warning(warn_message, context, update)
        return

    # Check that there isn't a previous reject job for the user.
    if context.job_queue.get_jobs_by_name(str(update.effective_user.id)):
        # TODO: Log a warning with the update.
        return

    # Get the user object through `get_chat`.
    user = await context.bot.get_chat(chat_id=update.effective_user.id)

    # Send them a welcome message.
    blocked = False
    try:
        await context.bot.send_message(chat_id=user.id, text=config["welcome_msg"])
    except Forbidden:
        # The user blocked me but sent a join request.
        blocked = True

    # Register in bot_data.
    mention = mention_html(user.id, user.first_name)
    context.bot_data["user_mentions"][user.id] = mention

    # Message to approve_group.
    message = f"{mention} (<code>{user.id}</code>) has sent a join request o/"
    if blocked:
        message += "\nBot seems to be blocked by the user."

    kwargs = {
        "chat_id": config["approve_group_id"],
        "text": message,
        "reply_markup": create_buttons(user.id)
    }
    # Optional topic (if no falsy value provided).
    if config["requests_appr_tid"]:
        kwargs["message_thread_id"] = config["requests_appr_tid"]

    send_message = await context.bot.send_message(**kwargs)

    if user.id in context.bot_data["messages_to_edit"]:
        # User seems to be active. Append this message.
        # TODO: Warn this case.
        context.bot_data["messages_to_edit"][user.id].append(send_message.message_id)
    else:
        # Register a list of messages to cleanup and next reply `message_id`.
        context.bot_data["messages_to_edit"][user.id] = [send_message.message_id]
        context.bot_data["last_message_to_user"][user.id] = send_message.message_id

    # Create a rejection_job and register it.
    delta = datetime.timedelta(minutes=config["expiration_minutes"])
    d = datetime.datetime.now(datetime.UTC) + delta
    context.job_queue.run_once(
        reject_job,
        when=d,
        user_id=user.id,
        name=str(user.id)
    )
    context.bot_data["user_expiration"][user.id] = str(d)


async def message_from_private(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles private chat messages."""

    user_id = update.effective_user.id
    # If user was banned log a warning and inform dev_chat.
    if user_id in context.bot_data["banned_users"]:
        msg = "Message received from banned user."
        await log_warning(msg, context, update)
        return

    # We can't check if user is currently in main_group join requests list.
    if update.effective_user.id not in context.bot_data["user_mentions"]:
        # We don't know this user.
        await update.effective_message.reply_text(
            config["disconnected_reply_msg"],
            do_quote=True
        )
        return

    elif update.effective_message.effective_attachment:
        # We don't allow attachments.
        await update.effective_message.reply_text(
            config["attachment_reply_msg"],
            do_quote=True
        )
        return

    else:
        # Send a message to approve_group.
        user_mention = context.bot_data["user_mentions"][user_id]

        # Define (keyword) args to send message to approve group.
        user_msg = update.effective_message.text_html_urled
        kwargs = {
            "chat_id": config["approve_group_id"],
            "text": f"{user_msg}\n\n{user_mention}, {config["received_msg"]}",
            "reply_to_message_id": context.bot_data["last_message_to_user"][user_id],
            "reply_markup": create_buttons(user_id)
        }
        # Optional topic (if no falsy value provided).
        if config["responses_appr_tid"]:
            kwargs["message_thread_id"] = config["responses_appr_tid"]

        message = await context.bot.send_message(**kwargs)
        context.bot_data["messages_to_edit"][user_id].append(message.message_id)
        context.bot_data["last_message_to_user"][user_id] = message.message_id

        # Optionally reply to user with a message of acknowledgment.
        if config["ack_reply_msg"]:
            await update.effective_message.reply_text(
                config["ack_reply_msg"],
                do_quote=True
            )

    # Kick the deadline.
    d = await update_job(context, str(user_id))
    context.bot_data["user_expiration"][user_id] = str(d)


async def message_from_group(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handles approve group messages.

    Only text reply messages in approve group ar handled by this function.
    If message starts with '!' is ignored.
    """
    if update.effective_message.text is None:
        # Message from group has no text (it's likely an attachment).
        await update.effective_message.reply_text(
            "Only text messages are handled."
        )
        return

    if update.effective_message.text.startswith("!"):
        return

    if not update.effective_message.reply_to_message.reply_markup:
        if update.effective_message.reply_to_message.from_user.id == context.bot.id:
            # Replied to a inactive bot message.
            await update.effective_message.reply_text(
                "You've replied to an inactive message."
            )
        return

    # We get the user id from the old reply markup.
    user_id = int(
        update.effective_message.reply_to_message.reply_markup.inline_keyboard[0][0].callback_data.split("_")[1]
    )

    # NOTE: We can't check if user is currently in main_group join requests list.
    if user_id not in context.bot_data["user_mentions"]:
        # Replied to an active message, but user is not registered in bot_data.
        await update.effective_message.reply_text(
            "Something went wrong, the user is not in my records."
        )
        return

    # Update last reply id.
    context.bot_data["last_message_to_user"][user_id] = update.effective_message.message_id

    # Send a message to the user.
    blocked = False
    try:
        await context.bot.send_message(
            chat_id=user_id,
            text=update.effective_message.text,
        )
    except Forbidden:
        blocked = True

    # Send a message to approve group.
    if not blocked:
        text = f"Message sent to {context.bot_data['user_mentions'][user_id]}."
    else:
        text = f"\nBot seems to be blocked by {context.bot_data['user_mentions'][user_id]}."

    await update.effective_message.reply_text(text)

    # Kick the deadline.
    d = await update_job(context, str(user_id))
    context.bot_data["user_expiration"][user_id] = str(d)


async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Called when a reviewer press a keyboard markup button on a bot message.

    Currently doesn't inform to the user chat about the review.
    """
    message_id = update.callback_query.message.message_id
    data = update.callback_query.data.split("_") # '[y|n|b]_' + str(user_id)
    user_id = int(data[1])
    user_mention = context.bot_data["user_mentions"].setdefault(user_id, str(user_id))
    reviewer_mention = update.effective_user.mention_html()
    main_group_id = int(config["main_group_id"])
    approve_group_id = update.effective_chat.id
    dev_chat_id = int(config["dev_chat_id"])

    # Execute and define the text to finish user.
    # await update.callback_query.answer()
    try:
        if data[0] == "y": # Approve.
            await context.bot.approve_chat_join_request(
                chat_id=main_group_id,
                user_id=user_id,
            )
            # Optionally send a relay message to main group.
            if config["relay_msg"]:
                approved_msg = update.callback_query.message.text_html_urled
                kwargs = {
                    "chat_id": config["main_group_id"],
                    "text": f"{approved_msg}\n{config["relay_msg"]}",
                }
                # Optionally to a main group topic.
                if config["relay_main_tid"]:
                    kwargs["message_thread_id"] = config["relay_main_tid"]
                # Wait a second to let other bots messages first.
                await asyncio.sleep(1)
                await context.bot.send_message(**kwargs)

            text = f"{reviewer_mention}, join request approved."

        elif data[0] == "n": # Decline.
            await context.bot.decline_chat_join_request(
                chat_id=main_group_id,
                user_id=user_id,
            )
            text = f"{reviewer_mention}, join request declined."
        else: # Ban.
            try:
                await context.bot.ban_chat_member(
                    chat_id=main_group_id,
                    user_id=user_id
                )
                # Make sure to decline.
                # Doesn't seem to care if join request was already handled.
                await context.bot.decline_chat_join_request(
                    chat_id=main_group_id,
                    user_id=user_id
                )
                # TODO: Implement unban command.
                context.bot_data["banned_users"].add(user_id)
            except BadRequest as e:
                if e.message == "Participant_id_invalid":
                    # User is not a main_group participant.
                    # Api Error? Log a warning and inform dev chat.
                    warn_msg = "BadRequest error: Participant_id_invalid in ban trigger."
                    await log_warning(warn_msg, context, update)

            text = f"{reviewer_mention}, user banned."
    except BadRequest as e:
        if e.message == "Hide_requester_missing":
            # User is not in main_group join requests list.
            # Check bot_data. Update with this message if persistence failed.
            if user_id not in context.bot_data["messages_to_edit"]:
                context.bot_data["messages_to_edit"][user_id] = [message_id]
            elif message_id not in context.bot_data["messages_to_edit"][user_id]:
                context.bot_data["messages_to_edit"][user_id].append(message_id)
            text = (
                f"{reviewer_mention}, "
                f"the join request was already handled by someone else."
            )
        elif e.message == "Chat not found":
            # Bot is not a main group participant.
            text = "Bot is not a main group participant. Cleaning user registry anyway."
            warn_message =  text + f"\n{config["main_group_id"] = }"
            await log_warning(warn_message, context, update)
        else:
            raise

    except Forbidden:
        # The account got deleted.
        text = f"{reviewer_mention}, {user_mention}, user account got deleted."

    # Remove reject job.
    try:
        context.job_queue.get_jobs_by_name(str(user_id))[0].schedule_removal()
    except IndexError:
        # No job for the user. Persistence failed.
        warn_message =  f"IndexError trying to remove reject job user <code>{user_id}</code>."
        await log_warning(warn_message, context, update)

    # Finish the user
    await finish_user(
        context,
        text,
        approve_group_id,
        user_id,
        message_id,
        update,
    )


async def finish_user(
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
    chat_id: int,
    user_id: int,
    message_id: int = None,
    update: Update = None,
):
    """
    Deactivates the user.

    Sends a message to `approve_chat`, `message_id` will be replied.
    Remove buttons from bot messages keyboard markup.
    Cleans bot_data.
    """
    msg_kwargs = {
        "chat_id": chat_id,
        "text": text,
    }

    # TODO: Check if we need the message id as argument or can get it here.
    # Rejection job can only happen with user registered in the context.
    # Button callbacks can happen with unregistered users, but
    #  send us the message id in the update.
    if message_id is not None:
        msg_kwargs["reply_parameters"] = ReplyParameters(message_id)

    # Send message to approve chat.
    await context.bot.send_message(**msg_kwargs)

    # Remove messages markup.
    messages_to_edit = context.bot_data["messages_to_edit"].setdefault(user_id, [message_id])
    context.application.create_task(
        edit_buttons(context.bot, messages_to_edit), update
    )

    # Clean persistence.
    context.bot_data["messages_to_edit"].pop(user_id, None)
    context.bot_data["last_message_to_user"].pop(user_id, None)
    context.bot_data["user_mentions"].pop(user_id, None)
    context.bot_data["user_expiration"].pop(user_id, None)

    context.application.drop_chat_data(user_id)
    context.application.drop_user_data(user_id)


async def edit_buttons(bot: Bot, messages_to_edit: List[int]):
    """Removes buttons in (a list of) messages markup."""
    # Last messages first.
    for message_id in reversed(messages_to_edit):
        try:
            await bot.edit_message_reply_markup(
                chat_id=config["approve_group_id"],
                message_id=message_id,
                reply_markup=None,
            )
        except RetryAfter as e:
            # Avoid rate limit.
            await asyncio.sleep(e.retry_after)
            await bot.edit_message_reply_markup(
                chat_id=config["approve_group_id"],
                message_id=message_id,
                reply_markup=None,
            )
        # Edit one message per second.
        await asyncio.sleep(1)


async def post_stop(application: Application) -> None:
    """Informs application stop to dev chat."""
    await message_to_dev("Application stopped.", application.bot)


async def first_run_check(application: Application):
    """
    Do last things before start to run.

    Updates bot_data. Schedules reject_jobs.
    """
    b_d = application.bot_data

    # TODO: Load config in bot_data.

    # Create empty bot_data items if there are not previous ones.
    b_d.setdefault("messages_to_edit", {})
    b_d.setdefault("user_mentions", {})
    b_d.setdefault("last_message_to_user", {})
    b_d.setdefault("user_expiration", {})
    b_d.setdefault("banned_users", set())

    # Restore scheduled reject jobs from bot data.
    # We can't get a list of current main_group join requests.
    i = 0 # Expired index.
    for key, value in b_d["user_expiration"].items():
        user_id = key
        d = datetime.datetime.fromisoformat(value)
        now = datetime.datetime.now(datetime.UTC)
        if d < now:
            # Expired. Reschedule to one minute + i seconds from now
            d = now + datetime.timedelta(seconds=60+i)
            i += 1

        application.job_queue.run_once(
            reject_job,
            when=d,
            user_id=user_id,
            name=str(user_id)
        )

    # Check ids.
    try:
        main_group = await application.bot.get_chat(config["main_group_id"])
    except Exception as e:
        error_msg = (
            "\nBot can't get main group:",
            f" '{config["main_group_id"]}'.",
            f"\n{e}",
        )
        raise RuntimeError("".join(error_msg))
    if not main_group.permissions.can_send_messages:
        error_msg = (
            "Bot can't send messages to main group:",
            f" '{config["main_group_id"]}'."
        )
        raise RuntimeError("".join(error_msg))
    member = await application.bot.get_chat_member(config["main_group_id"], application.bot.id)
    if member.status not in [ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER]:
        error_msg = (
            "Bot hasn't admin rights in main group:",
            f" '{config["main_group_id"]}'."
        )
        raise RuntimeError("".join(error_msg))
    if (
        member.status == ChatMemberStatus.ADMINISTRATOR
        and not member.can_invite_users
    ):
        error_msg = (
            "Bot can't handle join requests in main group (invite users admin right):",
            f" '{config["main_group_id"]}'."
        )
        raise RuntimeError("".join(error_msg))

    try:
        approve_group = await application.bot.get_chat(config["approve_group_id"])
    except Exception as e:
        error_msg = (
            "\nBot can't get approve group:",
            f" '{config["approve_group_id"]}'.",
            f"\n{e}",
        )
        raise RuntimeError("".join(error_msg))
    if not approve_group.permissions.can_send_messages:
        error_msg = (
            "Bot can't send messages to approve group:",
            f" '{config["approve_group_id"]}'."
        )
        raise RuntimeError("".join(error_msg))

    try:
        dev_chat = await application.bot.get_chat(config["dev_chat_id"])
        await dev_chat.send_message("Apllication started.")
    except Exception as e:
        error_msg = (
            "\nBot can't send messages to dev chat:",
            f" '{config["dev_chat_id"]}'.",
            f"\n{e}",
        )
        raise RuntimeError("".join(error_msg))


if __name__ == "__main__":
    # Console logger.
    setup_logging()

    try:
        token, config = load_configs(ENV_TOKEN, ENV_CUSTOM_CONFIG)
    except (ValueError, RuntimeError) as e:
        logger.critical("Startup failed: %s", e)
        sys.exit(1)

    # File logger.
    setup_logging(log_path=config["log_path"], level=logging.INFO)

    persistence = PicklePersistence(filepath=config["state_path"])
    defaults = Defaults(
        parse_mode="html",
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )
    application = (
        ApplicationBuilder()
        .token(token)
        .defaults(defaults)
        .persistence(persistence)
        .post_init(first_run_check)
        .post_stop(post_stop)
        .build()
    )

    application.add_handler(ChatJoinRequestHandler(join_request))
    application.add_handler(
        MessageHandler(
            filters.Chat(config["approve_group_id"]) & filters.REPLY,
            message_from_group,
        )
    )
    application.add_handler(
        MessageHandler(filters.ChatType.PRIVATE, message_from_private)
    )
    application.add_handler(CallbackQueryHandler(button_callback))
    application.add_error_handler(error_handler)
    try:
        application.run_polling(
            allowed_updates=[
                Update.MESSAGE,
                Update.CHAT_JOIN_REQUEST,
                Update.CALLBACK_QUERY,
            ]
        )
    except RuntimeError as e:
        logger.critical("Startup failed: %s", e)
        sys.exit(1)
