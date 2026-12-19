class _Obj:
    """Как модели aiogram: всё, что не передали, — None (у Telegram почти все поля необязательные)."""
    def __init__(self, **k): self.__dict__.update(k)
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return None
class Message(_Obj): pass
class CallbackQuery(_Obj): pass
class ChatMemberUpdated(_Obj): pass
class InlineKeyboardButton(_Obj): pass
class InlineKeyboardMarkup(_Obj): pass
class BufferedInputFile(_Obj):
    def __init__(self, data, filename=None): self.data, self.filename = data, filename
class ReplyParameters(_Obj): pass
class BotCommand(_Obj): pass
class BotCommandScopeAllGroupChats(_Obj): pass
class BotCommandScopeAllPrivateChats(_Obj): pass
class ErrorEvent(_Obj): pass
class InputMediaDocument(_Obj): pass
class InlineQuery(_Obj): pass
class InlineQueryResultArticle(_Obj): pass
class InputTextMessageContent(_Obj): pass
class InlineQueryResultPhoto(_Obj): pass
class InputRichMessage(_Obj): pass
class InputRichMessageMedia(_Obj): pass
class InputMediaPhoto(_Obj): pass
class WebAppInfo(_Obj): pass
class ChatAdministratorRights(_Obj): pass
class CopyTextButton(_Obj): pass
class DisabledButton(_Obj): pass
class EphemeralMessageParameters(_Obj): pass
