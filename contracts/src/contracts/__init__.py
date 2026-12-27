"""The types the pieces talk through: CONTRACT.md as code.

gateway     what the dashboard and the Mac backend exchange (runs today)
companion   what the nodes on the drone's computer answer (runs today)
agent       the agent layer: skills, events, drone service, limits, model (designed, phases 12 to 17)
fakes       a stand-in for each piece of the agent layer, so its neighbours can be built without it

Runs on Python 3.10 and later, because the VM's ROS 2 needs 3.10.
"""
