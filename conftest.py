# Garante que "import api" funcione ao rodar `pytest` a partir da raiz do projeto.

import os

# Chave só para os testes; a aplicação real exige JWT_SECRET_KEY no ambiente.
os.environ.setdefault("JWT_SECRET_KEY", "ab" * 32)
