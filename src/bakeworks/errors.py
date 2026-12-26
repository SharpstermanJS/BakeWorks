"""Separate a brief sidebar status from useful failure details and the full log."""


class BakeFailure(RuntimeError):
    def __init__(self,summary,details):
        super().__init__(details)
        self.summary=summary
        self.details=details


def describe(error):
    if isinstance(error,BakeFailure):return error.summary,error.details
    details=str(error) or 'The bake failed without an explanation. Open the full log for more information.'
    text=details.casefold()
    if isinstance(error,OSError):summary='Unable to access a required file. Check Error Details.'
    elif 'zero decal coverage' in text:summary='Unable to bake this decal. Check Error Details.'
    elif 'receiver' in text:summary='Unable to assign a decal receiver. Check Error Details.'
    elif 'texture' in text and any(word in text for word in ('missing','not found','not be loaded','could not load')):
        summary='Unable to load a required texture. Check Error Details.'
    elif text.startswith('material ') or 'shader' in text:summary='Unable to bake this material. Check Error Details.'
    elif 'uv' in text or 'atlas' in text:summary='Unable to prepare the UV layout. Check Error Details.'
    elif 'object scale' in text or text.startswith('target scale'):summary='Unable to bake this geometry. Check object scale.'
    elif text.startswith('select '):summary='Unable to start the bake. Check the selection.'
    else:summary='Unable to complete the bake. Check Error Details.'
    return summary,details
