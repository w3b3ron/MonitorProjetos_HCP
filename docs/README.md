# MonitorProjetos HCP

Aplicação web interna para acompanhar projetos, prazos, responsáveis, atividades e tarefas. A versão do código neste repositório é **1.1.0**.

## Início rápido

O caminho recomendado é Docker Compose: configure `.env` com base em `.env.example`, gere valores diferentes para `POSTGRES_PASSWORD` e `JWT_SECRET_KEY` e informe `ADMIN_EMAIL` e `ADMIN_PASSWORD` para o primeiro administrador. Depois:

```sh
docker compose config
docker compose up --build -d
docker compose ps
```

O site fica em `http://localhost:8080` por padrão. Para instruções completas de instalação, rede, HTTPS, atualização e migração, use [Implantação com Docker](docker_deploy.md). Nunca execute `docker compose down -v` em um banco que contenha dados que devam ser preservados.

## Documentação

- [Manual do usuário e da implantação (PDF)](Manual_MonitorProjetos_HCP.pdf)
- [Novidades da versão 1.1.0 (PDF)](Manual_Novidades_v1.1.0.pdf)
- [Instalação Linux sem Docker](deploy_sem_docker.md)
- [Backup e restauração](Backup_e_Restauracao.md)
- [Importação de dados CSV](Importacao_CSV.md)
- [Guia técnico para continuidade do desenvolvimento](CONTINUIDADE_DO_PROJETO.md)

O manual principal foi escrito para a versão v1.008. O anexo v1.1.0 complementa esse manual e prevalece quando descreve fluxos alterados nessa versão. O HTML em `fonte/` é o arquivo editável usado para gerar o anexo.
