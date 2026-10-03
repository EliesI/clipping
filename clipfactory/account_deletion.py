"""Suppression d'un compte par son titulaire (spec D4 §5). Refusée tant qu'une tâche tourne sur une vidéo du compte
(elle écrirait des fichiers après la suppression). Ordre : abonnement résilié chez Stripe (en échec, rien n'est
supprimé), fichiers du stockage (vidéos du compte, envois), puis base (vidéos, puis compte : sessions, retours,
jetons, crédits, abonnement suivent en cascade). Restent : factures chez Stripe (obligation légale) et coûts par
tâche, anonymisés. L'appelant valide la transaction."""
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from clipfactory import billing, blobstore
from clipfactory.db.models import AppUser, EmailOutbox, LoginAttempt, UsageCost, Video
from clipfactory.pipeline.cleanup import has_open_tasks
from clipfactory.storage import upload_key, video_prefix


def busy(s: Session, user_id: int) -> bool:
    return any(has_open_tasks(s, vid) for vid in s.scalars(select(Video.id).where(Video.owner_id == user_id)))


def delete_account(s: Session, user: AppUser) -> None:
    billing.cancel_for_deletion(s, user.id)          # Stripe d'abord : en échec, BillingUnavailable, rien de supprimé
    video_ids = list(s.scalars(select(Video.id).where(Video.owner_id == user.id)))
    for video_id in video_ids:
        blobstore.delete_prefix(video_prefix(video_id))
    blobstore.delete_prefix(upload_key(user.id, ""))
    s.execute(update(UsageCost).where(UsageCost.user_id == user.id).values(user_id=None))
    if video_ids:
        s.execute(update(Video).where(Video.duplicate_of.in_(video_ids)).values(duplicate_of=None))
        s.execute(delete(Video).where(Video.id.in_(video_ids)))      # moments, clips, rendus, tâches en cascade
    s.execute(delete(EmailOutbox).where(EmailOutbox.to_email == user.email))
    s.execute(delete(LoginAttempt).where(LoginAttempt.email == user.email))
    s.delete(user)
