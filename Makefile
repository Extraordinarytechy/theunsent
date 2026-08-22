# SAM custom build for the Unsent agent.
# Bundles the agent package AND the curated dataset into the Lambda artifact,
# so the function is fully self-contained (no external dataset fetch at runtime).
#
# The target name must match: build-<FunctionLogicalId>
# SAM provides $(ARTIFACTS_DIR) as the output directory for the packaged code.

build-AgentFunction:
	@echo "Packaging agent code + dataset..."
	mkdir -p "$(ARTIFACTS_DIR)/agent"
	cp -r src/agent/. "$(ARTIFACTS_DIR)/agent/"
	mkdir -p "$(ARTIFACTS_DIR)/agent/data"
	cp data/historical_sources.json "$(ARTIFACTS_DIR)/agent/data/historical_sources.json"
	@echo "Done. Contents:"
	@ls -R "$(ARTIFACTS_DIR)" | head -40
