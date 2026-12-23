# crypto

Bitcoin sin clave: saldo, transacciones y direcciones contrarias de una dirección.

| Transform | Entrada | Salida |
|---|---|---|
| `crypto.btc.address` | `rastro.CryptoWallet` (BTC) | la propia cartera con `balance_sats`, `tx_count` y `data_provider`; `rastro.CryptoTransaction` (hasta el límite, con `amount` en BTC y `timestamp`) y carteras contrarias (≤ 25 por transacción) |

- La dirección se valida en local antes de llamar: base58check (`1…`, `3…`) o bech32/bech32m (`bc1…`) con su suma de
  control. Con suma mala, o una dirección de otra red, falla **sin hacer ninguna petición**.
- Una API (Esplora) con dos servidores: mempool.space primero y, si falla (5xx, 429, tiempo agotado o red),
  Blockstream. `data_provider` y la URL de la procedencia dicen cuál respondió. Si los dos dan 429, es
  `source_quota` (`QuotaExhausted`).
- Una dirección con miles de transacciones no se recorre: se piden páginas de 25 hasta el límite (tope duro de 8
  páginas) y se avisa («tiene N transacciones; solo se muestran las M más recientes»).
- Fuente `mempool` (2/s, caché de 10 min). Sin `personal_data`: son datos públicos de una cadena.

## Ethereum con clave (Etherscan V2, F6b-2)

| Transform | Entrada | Salida |
|---|---|---|
| `crypto.etherscan.address` | `rastro.CryptoWallet` (`0x…`) | la cartera con `balance_wei` y `balance_eth`; `rastro.CryptoTransaction` (≤ 25, con `amount` en ETH y `timestamp`) y carteras contrarias |

- Necesita la clave de Etherscan (`requires_api_key: etherscan`, desactivado hasta tenerla). Va en el parámetro `apikey`;
  a la procedencia se le pasa la URL sin ella y los errores de la fuente (200 con error en el JSON) se sustituyen por
  textos propios.
- Dos peticiones por consulta (saldo y lista). Ajuste `chain`: ethereum, polygon, arbitrum, linea o scroll (lista
  sin verificar); las cadenas de pago de Etherscan no se incluyen.
