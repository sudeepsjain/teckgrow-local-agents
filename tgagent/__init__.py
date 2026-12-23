"""TeckGrow Local Agents: a small language model and task agents that run on your own machine.

The core sets up a local model that fits the machine (GPU, NPU or CPU), runs a self-test,
and hosts agents. Each agent reads one kind of data and answers questions about it. Routine
questions are answered on the device; hard ones can go to a large model, masked first.
"""
__version__ = "0.1.0"
