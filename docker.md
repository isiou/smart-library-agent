```sh
docker run -d --name library-pg -e POSTGRES_PASSWORD=library123 -e POSTGRES_DB=library -p 5432:5432 postgres:16
```

```sh
docker run -d --name searxng -p 8080:8080 -v D:\searxng:/etc/searxng searxng/searxng
```
