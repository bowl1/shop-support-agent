"""Obtain a fresh Entra database token for each new physical connection."""
from functools import lru_cache

SCOPE='https://ossrdbms-aad.database.windows.net/.default'


@lru_cache
def database_credential():
    from azure.identity import DefaultAzureCredential
    return DefaultAzureCredential()


def supply_database_token(dialect, connection_record, args, parameters):
    parameters['password']=database_credential().get_token(SCOPE).token
