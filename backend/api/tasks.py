from celery import shared_task


@shared_task(queue="maintenance")
def warm_front_overview():
    """Pré-calcula o /api/front/overview/ para o pedido nunca pagar o cálculo a frio."""
    from api.front import warm_overview

    warm_overview()


@shared_task(queue="maintenance")
def sync_search() -> dict:
    """Mantém o índice do Typesense (entidades, temas, notícias novas ou com versão nova)."""
    from api import search
    from core import parameters

    if not parameters.get("search.enabled"):
        return {"skipped": "search.enabled=false"}
    return search.sync()

