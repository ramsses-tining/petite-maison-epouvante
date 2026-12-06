"""Point d'entrée de la commande de préparation du catalogue et des stocks."""

from app.db.session import SessionLocal
from app.services.demo_seed import seed_demo_data


def main() -> None:
    """Créer les entrées de catalogue et de stock manquantes puis afficher le bilan."""
    with SessionLocal.begin() as db:
        created = seed_demo_data(db)

    print(
        "Catalogue et stocks vérifiés : "
        f"{created['stores']} magasin(s), "
        f"{created['products']} produit(s), "
        f"{created['stocks']} ligne(s) de stock créée(s)."
    )


if __name__ == "__main__":
    main()
