# Importação de dados CSV

Use esta importação somente quando houver necessidade de trazer dados de outro sistema. Faça backup e ensaie em uma instância separada antes de importar em um ambiente existente. Para instalação nova, cadastre os dados pela aplicação.

Coloque os arquivos UTF-8 com cabeçalho em `migration_data/`. Arquivos ausentes são ignorados.

| Arquivo | Campos obrigatórios | Campos opcionais lidos |
| --- | --- | --- |
| `profiles.csv` | `id`, `email` | `full_name`, `role`, `approved`, `active` |
| `projects.csv` | `id` | `nome`, `tipo`, `escopo`, `unidades`, `beneficios`, `responsavel`, `prioridade`, `status`, `inicio`, `fim` |
| `history.csv` | `projeto_id` | `id`, `data_evento`, `inicio`, `fim`, `autor`, `descricao`, `proxima_acao`, `status_apos`, `relacao`, `tarefas` |
| `units.csv` | `name` | — |
| `project_responsibles.csv` | `project_id`, `user_id` | — |

Datas usam `AAAA-MM-DD`. Em `history.csv`, `inicio` e `fim` devem ser informados juntos; `tarefas`, quando preenchido, deve conter JSON válido.

## Executar com Docker Compose

Na raiz do repositório:

```sh
docker compose cp ./migration_data api:/tmp/
docker compose exec api python -m api.import_data /tmp/migration_data
```

Sem Docker, execute `python -m api.import_data <pasta>` dentro do ambiente virtual, com as variáveis da API configuradas. Veja o procedimento de ambiente em [Implantação Linux sem Docker](deploy_sem_docker.md).

## Limites e cuidados

- Perfis e projetos são associados por ID; perfis também podem ser associados por e-mail. IDs de usuários são mapeados por e-mail quando necessário.
- Unidades e vínculos existentes são ignorados, mas a importação não é totalmente idempotente: registros de histórico sem `id` numérico podem ser duplicados ao executar novamente.
- Senhas, sessões e tokens antigos não são importados. Os usuários precisam definir novas senhas.
- CSVs contêm dados sensíveis. Não os envie ao Git; remova os arquivos do servidor quando a migração for validada.
- Confira as contagens, os vínculos e as permissões antes de liberar o sistema.
