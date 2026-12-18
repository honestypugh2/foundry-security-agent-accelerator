# Run every target from demos/mccp-multicloud-control-plane
RG        ?= rg-contoso-mccp
MODE      ?= local
LOCATION  ?= eastus2
ATTACH_RG ?=
BICEP_MAIN   = infra/mccp/main.bicep
ATTACH_FLAG  = $(if $(ATTACH_RG),--attach-rg $(ATTACH_RG),)
.DEFAULT_GOAL := demo

.PHONY: demo test bicep-build whatif deploy clean lightning-local lightning-preflight lightning-azure lightning-measure lightning-reset lightning-capture

lightning-local:
	MCCP_ARTIFACTS_DIR=$$(mktemp -d /tmp/mccp-lt.XXXXXX) uv run python -m mccp lightning run --mode local --step --color

lightning-preflight:
	uv run python -m mccp lightning preflight --mode azure

lightning-azure:
	uv run python -m mccp lightning run --mode azure --authorize --confirm-rg $(RG) --step --color

lightning-measure:
	uv run python -m mccp lightning measure --mode azure --authorize --confirm-rg $(RG)

lightning-reset:
	uv run python -m mccp lightning reset --mode $(MODE) --authorize --confirm-rg $(RG)

lightning-capture:
	uv run python -m mccp lightning capture --mode local && uv run python -m mccp lightning capture --mode azure --authorize --confirm-rg $(RG)

demo:
	uv run python -m mccp demo --mode local --color

test:
	uv run pytest -q

bicep-build:
	az bicep build --file $(BICEP_MAIN) --stdout > /dev/null && echo "bicep OK"

# preview only, deploys nothing. Example: make whatif ATTACH_RG=<your-fsa-lab-rg>
whatif:
	bash infra/mccp/deploy.sh --rg $(RG) --location $(LOCATION) $(ATTACH_FLAG) --what-if-only

deploy:
	bash infra/mccp/deploy.sh --rg $(RG) --location $(LOCATION) $(ATTACH_FLAG)

clean:
	rm -rf artifacts/mccp
