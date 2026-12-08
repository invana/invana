"""Invana Web: connectors that read the web through a service that does the fetching.

The engine holds no scraping code: the service (CRW, Firecrawl) fetches, searches and extracts; this package shapes
what comes back into datasets a load reads. Its first kind, ``web-pages``, is ``invana_web.pages``:

    shape.py    a model's types as the shape a page is extracted into, and an extract split into node and edge rows
    service.py  the service's v1 API: scrape with a schema, search, crawl
    sets.py     page sets, fetches and their datasets, kept in the connection's own folder
    routes.py   the page set routes, registered through ``invana.extensions``
    kinds.py    the ``web.propose`` skill and its ``page_set.*`` proposal kinds, through ``invana.tools``

The design: specs/connectors/web/README.md in invana-product-docs.
"""
