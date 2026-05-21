# Docker Run Services

此文档用于手动部署参考。

## Postgresql DB

```sh
docker run -d --name library-pg -e POSTGRES_PASSWORD=library123 -e POSTGRES_DB=library -p 5432:5432 postgres:16
```

## SearXNG

配置参考 `searxng/settings.yml`。

运行下述命令后将上述的 `settings.yml` 覆盖到 `C:\searxng` 下即可。

```sh
docker run -d --name searxng -p 8080:8080 -v C:\searxng:/etc/searxng searxng/searxng
```
