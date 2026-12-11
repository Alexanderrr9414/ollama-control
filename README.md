# Ollama Control

Aplicación de escritorio (GTK 3) para **encender, apagar y controlar el inicio automático de Ollama** en Linux Mint / Ubuntu desde el menú de aplicaciones, evitando que consuma RAM cuando no lo estás usando.

![Vista previa de Ollama Control](screenshots/ollama-control.png)

## Qué hace

- **Muestra el estado en tiempo real**: si Ollama está activo o apagado, cuánta **RAM** consume y qué **modelos** están cargados en memoria (`/api/ps`).
- **Botón rápido de Encender / Apagar**: inicia o detiene `ollama.service` (y cualquier proceso local `ollama` del usuario).
- **Control del arranque automático**: permite activar o desactivar `ollama.service` al iniciar el PC (`systemctl enable` / `systemctl disable`).
- **Accesos directos en el menú**: al hacer clic derecho sobre *Ollama Control* en el menú de aplicaciones aparecen acciones rápidas para **Iniciar Ollama** y **Apagar Ollama**.

## Instalación en el menú de aplicaciones

Ejecuta una vez desde esta carpeta:

```bash
./install.sh
```

El instalador:
1. Registra **Ollama Control** en `~/.local/share/applications/` con su icono para que aparezca al buscarlo en el menú.
2. Si detecta `ollama.service` activado al arranque, te pregunta si quieres ejecutar `sudo systemctl disable --now ollama` para que deje de iniciarse solo y se apague de inmediato.
3. Opcionalmente instala una regla en `/etc/polkit-1/rules.d/50-ollama-control.rules` para poder encender y apagar `ollama.service` sin pedir contraseña cada vez.

## Uso por terminal (opcional)

```bash
ollama-control              # Abre la ventana gráfica
ollama-control --status     # Muestra estado, arranque y RAM
ollama-control --start      # Inicia Ollama
ollama-control --stop       # Apaga Ollama
ollama-control --toggle     # Alterna encendido/apagado
```

## Desinstalar

```bash
./uninstall.sh
```

## Autor y GitHub

- GitHub: [@Alexanderrr9414](https://github.com/Alexanderrr9414)
- Repositorio: [Alexanderrr9414/ollama-control](https://github.com/Alexanderrr9414/ollama-control)

