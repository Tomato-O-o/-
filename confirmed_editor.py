"""Run the current local editor without disturbing the logged-in preview on 18730."""
import os
import app as editor

editor.PORT = 18734 if os.environ.get('JIANXU_EDITOR_PORT') == '18734' else 18733
editor.URL = f'http://127.0.0.1:{editor.PORT}'
app = editor.app
