# JoinRequestChatBot
<sub>(A fork of https://github.com/Poolitzer/JoinRequestChatBot)</sub>

This is a small bot which forwards all chats from people trying to join your group to a second group (probably consistent of your admins), and all messages from that second group back to the proper private chat.

There will be three buttons below all the messages belonging to an applying user: ✅, ❌ and 🛑. ✅ approves the join request, ❌ declines, and 🛑 bans the users (forever), so they can't reapply to join the group.

Only text messages are supported, a wanting-to-join user message will reply to the last one in chat, so you can mute the second chat and won't miss a follow-up to your conversation.

You can send a reply with a !, the bot ignores these messages.

Also features a configurable 24 hour timer after the last send message, after which the wanting-to-join users join request is rejected.

Add the bot with add member + ban users right in the main group.

---

## Adaptaciones de OSM-AR

- Usamos [`uv`](https://docs.astral.sh/uv/) para el entorno Python (igualmente actualizamos `requirements.txt`).
- Las variables están configuradas por defecto en el archivo `config.yaml`. Pueden ser sobreescritas por un archivo de configuraciones personalizadas.
- El token del bot y la ruta al archivo de configuraciones personalizadas se cargan como variables de entorno.

### Instalación rápida

1. Clonar el repositorio:
```bash
git clone https://codeberg.org/caprieldeluca/JoinRequestChatBot.git && cd JoinRequestChatBot
```

2. Sincronizar el entorno Python:
```bash
uv sync
```

3. Editar el archivo de configuraciones por defecto (IDs requeridas):
```bash
nano config.yaml
```

4. Correr el bot:
```bash
TOKEN="Your:Token-Here" uv run bot.py
```

### Instalación personalizada

1. Copiar el archivo de configuración y editarlo:
```bash
cp config.yaml custom_config.yaml && nano custom_config.yaml
```

2. Copiar el archivo de variables de entorno y editarlo:
```bash
cp .env.example .env && nano .env
```

3. Crear un script que ejecute el bot con entorno personalizado. Por ejemplo:
```bash
#!/usr/bin/env bash
set -eu

# Rutas (adaptar y endurecer según corresponda)
ENV_FILE=".env"
PYTHON=".venv/bin/python"
BOT="bot.py"

# Exportar variables de entorno
set -a
source "$ENV_FILE"
set +a

# Ejecutar el Bot
exec "$PYTHON" "$BOT"
```

### Configuración

La configuración se encuentra en [config.yaml](config.yaml) y debe ser editado o reemplazado (`$ENV_FILE`).

Se requieren tres id de chat (pueden repetirse):

*Nota*: Para obtener los ids, teniendo esta aplicación cerrada, se puede mencionar al bot en un mensaje y revisar [https://api.telegram.org/bot<TOKEN>/getUpdates](https://api.telegram.org/bot<TOKEN>/getUpdates).

- `dev_chat_id `: chat privado al que se envían mensajes de registro.
- `main_group_id`: grupo principal en el que se reciben las solicitudes de unión. El bot debe tener permiso para administrarlas. No necesita permiso de lectura en el grupo.
- `approve_group_id`: grupo de aprobación, al que se envían los mensajes de los usuarios que solicitan unirse. El bot les escribe por chat privado un mensaje de bienvenida, por ejemplo solicitando una presentación como respuesta. En este grupo, las respuestas a mensajes de usuarios (exceptuando las que empiezan con `'!'`), se reenvían a su chat privado.

Se pueden configurar temas (*topics*) en los grupos:
- `requests_appr_tid`: tema (del grupo de aprobación) al que llega el aviso de solicitud (casi spam).
- `responses_appr_tid`: tema al que llegan las respuestas de los usuarios.
- `relay_main_tid`: tema de relay de aprobaciones en el grupo principal. Si se configura un mensaje de relay (ver `relay_msg` más abajo), entonces se reenvía al grupo principal el mensaje del usuario al que se le presionó el botón de aceptación (por ejemplo, al de su presentación).

En el servidor se almacenan dos ficheros que pueden ser renombrados:
- `state_path`: ubicación donde guardar el estado del bot (pickle de Python) entre reinicios. Conserva las solicitudes y sus estampas de tiempo.
- `log_path`: ubicación de los mensajes de registro.

Las solicitudes tienen tiempo de expiración. Se rechazan automáticamente pasado un tiempo sin interactuar con el usuario:
- `expiration_minutes`: minutos desde la última interacción entre el bot y el usuario para rechazar automáticamente la solicitud.

Los mensajes del bot se pueden configurar según a cuál chat o grupo corresponden:
- Mensajes que se envían al chat privado del usuario:
 - `welcome_msg`: mensaje que envía el bot a cada usuario que solicita unirse al grupo principal.
 - `expired_msg`: mensaje informando al usuario si su solicitud expiró automáticamente.
 - `disconnected_reply_msg`: mensaje que el bot envía al usuario si éste le escribe no teniendo una solicitud abierta en el grupo principal.
 - `attachment_reply_msg`: mensaje con el que el bot responde si le envían adjuntos en un mensaje (solo acepta mensajes de texto).
 - `ack_reply_msg`: mensaje opcional que el bot le puede enviar al usuario en respuesta a sus mensajes, para notificarle la recepción.
- Mensajes que se envían al grupo de aprobación:
 - `approve_bttn_msg`: mensaje para el botón de aprobación.
 - `decline_bttn_msg`: mensaje para el botón de rechazo.
 - `ban_bttn_msg`: mensaje para el botón de baneo.
 - `received_msg`: mensaje para agregar al final de cada mensaje de los usuarios. Sufijo de `'{mention}, '`. Se incluye también en el relay.
 - Mensajes que se envían al grupo principal:
 -  `relay_msg`: mensaje para agregar al final del mensaje del usuario, una línea debajo del mensaje de recibido, en el grupo principal, cuando se acepta una solicitud. Un valor falso (incluyendo cadena vacía) desactiva el relay.

### Otros cambios

Ver la lista completa de cambios en [CHANGELOG.md](CHANGELOG.md).
