from datetime import date, datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200), default="")
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    role: Mapped[str] = mapped_column(String(20), default="user")
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Aumenta ao trocar a senha ou inativar a conta; tokens emitidos antes deixam de valer.
    session_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    reset_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reset_token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    project_assignments: Mapped[list["ProjectResponsible"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint(
            "status IN ('Não iniciado', 'No prazo', 'Atrasado', 'Pausado', 'Bloqueado', 'Concluído')",
            name="ck_projects_status_allowed",
        ),
        CheckConstraint(
            "percentual_conclusao BETWEEN 0 AND 100",
            name="ck_projects_percentual_conclusao_range",
        ),
        CheckConstraint(
            "etapa IN ('Não iniciado', 'Em andamento', 'Em validação', 'Aguardando terceiro', 'Em espera', 'Bloqueado', 'Concluído')",
            name="ck_projects_etapa_allowed",
        ),
    )

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    nome: Mapped[str] = mapped_column(String(300))
    tipo: Mapped[str] = mapped_column(String(80), default="Outros")
    escopo: Mapped[str] = mapped_column(Text, default="")
    unidades: Mapped[str] = mapped_column(Text, default="")
    beneficios: Mapped[str] = mapped_column(Text, default="")
    responsavel: Mapped[str] = mapped_column(Text, default="")
    objetivo: Mapped[str] = mapped_column(Text, default="", server_default="")
    area_solicitante: Mapped[str] = mapped_column(String(200), default="", server_default="")
    solicitante: Mapped[str] = mapped_column(String(200), default="", server_default="")
    prioridade: Mapped[str] = mapped_column(String(40), default="Média")
    criticidade: Mapped[str] = mapped_column(String(40), default="Média", server_default="Média")
    inicio: Mapped[date | None] = mapped_column(Date, nullable=True)
    fim: Mapped[date | None] = mapped_column(Date, nullable=True)
    fim_previsto: Mapped[date | None] = mapped_column(Date, nullable=True)
    fim_real: Mapped[date | None] = mapped_column(Date, nullable=True)
    percentual_conclusao: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    tecnologias: Mapped[str] = mapped_column(Text, default="", server_default="")
    dependencias: Mapped[str] = mapped_column(Text, default="", server_default="")
    riscos: Mapped[str] = mapped_column(Text, default="", server_default="")
    esforco_horas: Mapped[float] = mapped_column(Float, default=0, server_default="0")
    status: Mapped[str] = mapped_column(String(80), default="Não iniciado")
    etapa: Mapped[str] = mapped_column(String(40), default="Não iniciado", server_default="Não iniciado")
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    history: Mapped[list["History"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    responsibles: Mapped[list["ProjectResponsible"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    comments: Mapped[list["ProjectComment"]] = relationship(cascade="all, delete-orphan")
    entregas: Mapped[list["Entrega"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="Entrega.id",
    )


class Entrega(Base):
    __tablename__ = "entregas"
    __table_args__ = (
        CheckConstraint(
            "status IN ('Pendente', 'Em andamento', 'Concluído', 'Atrasado')",
            name="ck_entregas_status_allowed",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    projeto_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    descricao: Mapped[str] = mapped_column(Text)
    data_prevista: Mapped[date | None] = mapped_column(Date, nullable=True)
    data_real: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(40), default="Pendente", server_default="Pendente")
    responsavel: Mapped[str] = mapped_column(String(200), default="", server_default="")
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), server_default=func.now(),
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc), server_default=func.now(),
    )

    project: Mapped[Project] = relationship(back_populates="entregas")


class History(Base):
    __tablename__ = "history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    projeto_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    data_evento: Mapped[date] = mapped_column(Date, default=date.today)
    inicio: Mapped[date | None] = mapped_column(Date, nullable=True)
    fim: Mapped[date | None] = mapped_column(Date, nullable=True)
    autor: Mapped[str] = mapped_column(String(200), default="")
    descricao: Mapped[str] = mapped_column(Text, default="")
    proxima_acao: Mapped[str] = mapped_column(Text, default="")
    status_apos: Mapped[str] = mapped_column(String(80), default="Não iniciado")
    relacao: Mapped[str] = mapped_column(String(100), default="")
    tarefas: Mapped[list[dict]] = mapped_column(JSONB, default=list)
    # Versão do registro, para impedir que uma edição sobrescreva outra.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
        default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc),
    )

    project: Mapped[Project] = relationship(back_populates="history")


class Unit(Base):
    __tablename__ = "units"

    name: Mapped[str] = mapped_column(String(120), primary_key=True)


class ProjectResponsible(Base):
    __tablename__ = "project_responsibles"

    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)

    project: Mapped[Project] = relationship(back_populates="responsibles")
    user: Mapped[User] = relationship(back_populates="project_assignments")


class ProjectComment(Base):
    """Comentário ou observação sobre um projeto. Some junto com o projeto; o log de alterações guarda um trecho."""
    __tablename__ = "project_comments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    author_name: Mapped[str] = mapped_column(String(320), default="")
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditLog(Base):
    """Log de alterações dos projetos. Somente inserção: nenhuma rota edita ou apaga registros.

    Sem chaves estrangeiras de propósito: o registro precisa sobreviver à exclusão do projeto
    ou do usuário, por isso guarda também o nome do projeto e do autor no momento da alteração.
    """
    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_log_project_created", "project_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    project_id: Mapped[str] = mapped_column(String(80), index=True)
    project_name: Mapped[str] = mapped_column(String(300), default="")
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    actor_name: Mapped[str] = mapped_column(String(320), default="Sistema")
    action: Mapped[str] = mapped_column(String(40), index=True)
    entity: Mapped[str] = mapped_column(String(20), default="project")
    entity_label: Mapped[str] = mapped_column(Text, default="")
    changes: Mapped[list[dict]] = mapped_column(JSONB, default=list)


class AuditLogViewer(Base):
    """Quem pode ler um registro do log depois que o projeto deixou de existir.

    Só é preenchida na exclusão de um projeto, com os responsáveis daquele momento. Enquanto o projeto
    existe, a visibilidade vem de project_responsibles.
    """
    __tablename__ = "audit_log_viewers"

    audit_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    user_id: Mapped[str] = mapped_column(String(36), primary_key=True, index=True)


class AuthAttempt(Base):
    """Tentativas de autenticação recentes, para bloquear tentativas repetidas de senha (kind: login_failed | signup)."""
    __tablename__ = "auth_attempts"
    __table_args__ = (
        Index("ix_auth_attempts_email_kind_created", "email", "kind", "created_at"),
        Index("ix_auth_attempts_ip_kind_created", "ip", "kind", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(20))
    email: Mapped[str] = mapped_column(String(320), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)


class ProjectView(Base):
    __tablename__ = "project_views"

    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    viewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    # Última vez que o responsável viu o log de alterações do projeto (viewed_at só guarda a primeira abertura).
    changes_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)