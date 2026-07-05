"""Serveur MCP — expose la chaîne factuelle de noregress à un agent.

Le serveur n'appelle aucun LLM : diff AST, références, chaînes d'appelants,
couverture, A/B et golden run sont des calculs locaux. Le raisonnement
sémantique est fait par l'agent MCP appelant.
"""
