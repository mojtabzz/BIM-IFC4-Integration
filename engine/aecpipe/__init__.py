"""aecpipe — AI-orchestrated building design pipeline.

geotech   : soil verifications before PLAXIS (EC7 / NTC 2018 / ASD)
structure : frame generation, OpenSeesPy analysis, EC8 lateral force method, EC2 design, ETABS adapter
revit     : material and family-type definitions and the build spec for Revit (MCP / pyRevit)
pipeline  : runs everything from one project JSON and writes the audit-portal project
"""
__version__ = "0.1.0"
