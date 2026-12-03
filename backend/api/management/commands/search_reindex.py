from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Apaga e recria as coleções do Typesense e indexa tudo (entidades, temas, notícias)."

    def add_arguments(self, parser):
        parser.add_argument("--sync", action="store_true", help="Só sincroniza (sem apagar as coleções)")

    def handle(self, *args, **options):
        from api import search

        self.stdout.write(str(search.sync(full=True) if options["sync"] else search.reindex()))
