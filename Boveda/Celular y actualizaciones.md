# Celular y actualizaciones

## Fotos desde el celular (por Wi-Fi, sin nube)
1. En la app de la PC: botón **📱 Celular** (abajo a la izquierda) → aparece un código QR.
2. El celular debe estar en el **mismo Wi-Fi**. Escanea el QR con la cámara.
3. Elige el producto (o **+ Producto nuevo con foto**), toma la foto y pulsa **Enviar a la PC**.
4. La foto se reduce en el celular (máx. 1280 px) y viaja directo a la PC. Aparece sola en **Inventario**.

- Las fotos se guardan en `datos/fotos/`.
- El QR lleva un **token secreto** (`datos/config.json`): sin él, nadie más en el Wi-Fi puede ver ni subir nada.
- La PC debe estar **encendida con la app abierta**. La primera vez Windows pregunta por el firewall: permitir en *red privada*.
- Puerto: 8765 (si está ocupado, usa el siguiente).

## Actualizaciones (GitHub Releases)
- Al abrir, la app consulta GitHub. Si hay versión nueva, muestra un aviso arriba con **Actualizar ahora**.
- Descarga el `.exe` nuevo, reemplaza al actual y se reinicia. Los datos (`datos/`) no se tocan.

### Cómo publicar una versión nueva
1. Cambia el código y súbelo al repo.
2. Crea y sube una etiqueta con el número de versión:
   ```powershell
   git tag v1.1.0
   git push origin v1.1.0
   ```
3. GitHub Actions compila el `.exe` y crea el Release solo (`.github/workflows/release.yml`).
4. Las PC con la app abierta verán el aviso en su próximo arranque.

## Problemas conocidos
- **Windows bloquea el `.exe`** ("Application Control policy"): pasa con *Smart App Control* porque el `.exe` no está firmado. Usa `Iniciar.bat` (abre la app con Python), o en el aviso de SmartScreen: *Más información → Ejecutar de todas formas*.

Volver a [[Inicio]]
