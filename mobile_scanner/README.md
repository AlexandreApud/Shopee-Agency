# Shopee SPX Mobile Scanner (Docker LAN + iPhone Safari)

Aplicação web local rodando em container **Docker** projetada para substituir o coletor lento por um **iPhone (Safari)** na rede Wi-Fi da agência, cobrindo:

1. **Recebimento (Postagem + Devolução)** — espelho de `https://sp.spx.shopee.com.br/inbound-management/receive-task`
   - QR Code de postagem comum: bipagem contínua ultrarrápida sem pop-up.
   - Código de barras de devolução: pausa o scanner e abre **pop-up de impressão da etiqueta**.
2. **Retirada de Comprador (*Self-Collection*)** — espelho de `https://sp.spx.shopee.com.br/outbound-management/self-collection-outbound`
   - Digita o código de retirada do cliente -> identifica o comprador e pacotes -> abre câmera QR -> clica em **Concluir Retirada**.

---

## Como Subir no Docker (Passo a Passo)

### 1. Configurar variáveis de ambiente
Dentro da pasta `mobile_scanner/`, copie `.env.example` para `.env`:
```powershell
Copy-Item .env.example .env
```
Edite `LAN_HOST_IP` no `.env` colocando o IP Wi-Fi do seu PC (descubra com `ipconfig`, ex: `192.168.1.15`).

### 2. Testar imediatamente no iPhone (Modo Simulação `mock`)
No terminal dentro de `mobile_scanner/`:
```powershell
docker build -t spx-mobile-scanner .
docker run -d --name spx-mobile-scanner --restart unless-stopped --shm-size=1g --env-file .env -p 8443:8443 -v "${PWD}\session:/app/session" -v "${PWD}\certs:/app/certs" spx-mobile-scanner
```
*(Ou, se o plugin `docker compose` estiver instalado: `docker compose up -d --build`)*

### 3. Abrir no Safari do iPhone
1. Conecte o iPhone na **mesma rede Wi-Fi** do PC.
2. Abra o Safari em: `https://<IP-DO-SEU-PC>:8443`
3. Na primeira vez, o Safari avisará sobre o certificado local autoassinado: toque em **"Mostrar Detalhes"** -> **"visitar este site"**.
4. Libere a permissão da câmera quando o iOS perguntar.

### 4. Ativar Modo Produção com a Shopee Real (`playwright`)
1. No PC (Windows), execute uma vez para fazer login Google + 2FA e salvar a sessão:
   ```powershell
   python scripts/capture_shopee_session.py --inspect
   ```
2. Altere no `.env`:
   ```env
   SHOPEE_DRIVER_MODE=playwright
   ```
3. Reinicie o container Docker:
   ```powershell
   docker restart spx-mobile-scanner
   ```
