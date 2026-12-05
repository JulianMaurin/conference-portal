"""Shared bits for the project's ModelAdmin classes."""

from django.contrib.admin import ActionLocation


#: Offer an action in the change list and on a single object's change form (Django 6.1). On the form
#: the action runs on that one object and the admin returns to it.
LIST_AND_FORM = (ActionLocation.CHANGE_LIST, ActionLocation.CHANGE_FORM)
