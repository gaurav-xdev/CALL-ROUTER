.PHONY: up down restart logs ps build healthcheck backup shell-router shell-asterisk test

up:
	docker compose up -d --build

down:
	docker compose down

restart:
	docker compose restart

logs:
	docker compose logs -f --tail=200

ps:
	docker compose ps

build:
	docker compose build

healthcheck:
	bash scripts/healthcheck.sh

backup:
	bash scripts/backup.sh

shell-router:
	docker compose exec router /bin/sh

shell-asterisk:
	docker compose exec asterisk asterisk -rvvv

test:
	cd router && pip install -q -r requirements.txt && pytest -v
