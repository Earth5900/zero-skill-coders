from smg import create_app, socketio
from config import Config

app = create_app(Config)

if __name__ == '__main__':
    ssl_kwargs = {}
    if Config.TLS_CERT_PATH and Config.TLS_KEY_PATH:
        ssl_kwargs = {'certfile': Config.TLS_CERT_PATH, 'keyfile': Config.TLS_KEY_PATH}
    socketio.run(
        app,
        host=Config.HOST,
        port=Config.PORT,
        debug=Config.DEBUG,
        allow_unsafe_werkzeug=True,
        **ssl_kwargs,
    )
