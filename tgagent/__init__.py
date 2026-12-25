"""TeckGrow Local Agents: a small language model and task agents that run on your own machine.

The core sets up a local model that fits the machine (GPU, NPU or CPU), runs a self-test,
and acts as the orchestrator. Connectors bring data in from sources you consent to (a folder,
an MCP server); agents answer questions from that data. Routine questions are answered on the
device; hard ones can go to a large model, masked and leak-checked first, if you turn it on.
"""
__version__ = "0.2.0"
