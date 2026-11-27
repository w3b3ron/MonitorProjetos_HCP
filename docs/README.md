# MonitorProjetos HCP

Aplicação web interna para acompanhar projetos, prazos, responsáveis, atividades e tarefas. A versão do código neste repositório é **1.2.0**.

## Início rápido

O caminho recomendado é Docker Compose: configure `.env` com base em `.env.example`, gere valores diferentes para `POSTGRES_PASSWORD` e `JWT_SECRET_KEY` e informe `ADMIN_EMAIL` e `ADMIN_PASSWORD` para o primeiro administrador. Depois:

```sh
docker compose config
docker compose up --build -d
docker compose ps
```

O site fica em `http://localhost:8080` por padrão. Para instruções completas de instalação, rede, HTTPS, atualização e migração, use [Implantação com Docker](docker_deploy.md). Nunca execute `docker compose down -v` em um banco que contenha dados que devam ser preservados.

## Novidades da versão 1.2.0

- **Comentários:** aba **Comentários** dentro do projeto, visível para administradores, criador e responsáveis. Cada um edita o próprio comentário (marcado como "editado") e exclui o seu; o administrador também exclui os de outros. Tudo fica registrado no log de alterações, e comentários novos entram no aviso de novidades dos responsáveis. A tabela `project_comments` é criada sozinha ao reiniciar a API.
- **Kanban:** tela **Kanban** (e link "Ver em quadro" na lista de projetos) com uma coluna por status. O status do projeto continua vindo da atividade mais recente, então mover um cartão (arrastando, ou pelo seletor "Mover para…", que também funciona no celular) abre o formulário de nova atividade já com o status de destino e um texto sugerido. Nada muda até a atividade ser salva. Só administrador, criador e responsáveis movem cartões.

## Documentação

- [Manual do usuário e da implantação (PDF)](Manual_MonitorProjetos_HCP.pdf)
- [Novidades da versão 1.1.0 (PDF)](Manual_Novidades_v1.1.0.pdf)
- [Novidades da versão 1.2.0 (PDF)](Manual_Novidades_v1.2.0.pdf)
- [Instalação Linux sem Docker](deploy_sem_docker.md)
- [Backup e restauração](Backup_e_Restauracao.md)
- [Importação de dados CSV](Importacao_CSV.md)
- [Guia técnico para continuidade do desenvolvimento](CONTINUIDADE_DO_PROJETO.md)

O manual principal foi escrito para a versão v1.008. Os anexos v1.1.0 e v1.2.0 complementam esse manual e prevalecem quando descrevem fluxos alterados nessas versões. O HTML em `fonte/` é o arquivo editável usado para gerar o anexo.
