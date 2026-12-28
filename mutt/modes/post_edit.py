# mutt/modes/post_edit.py

import wx
from .base_mode import BaseMode
from mutt.logic.placeholders import placeholders_match, repair_placeholder_case

class PostEditMode(BaseMode):
    """
    Mode to improve the current translation, changing only what needs it.
    """
    def __init__(self, app_context, aiserver):
        super().__init__(app_context, aiserver)
        self.name = "Post-edit Translation"
        self.description = "Suggests a corrected version of the translation. Press Enter on the result to use it."

    def get_ui_layout(self, parent):
        return wx.BoxSizer(wx.VERTICAL)

    def execute(self, data):
        """
        Returns the improved translation as a one-item list, so a translation
        with several lines stays one result.
        """
        source, target = data.get("source_text", ""), data.get("target_text", "")
        if not target.strip():
            raise ValueError("there is no translation to post-edit yet.")

        app = self.app_context
        response, _ = self.aiserver._execute_single_prompt(
            f"You are post-editing a translation from '{app.source_language}' to '{app.target_language}'. "
            "Fix wrong meaning, omissions, additions, grammar, spelling and unnatural wording. Keep everything "
            "that is already good, and keep placeholders, tags and line breaks exactly as in the source. "
            "If nothing needs fixing, repeat the translation unchanged. Answer only with the final "
            f"translation, no quotes and no comments.\n\nSource:\n{source}\n\nTranslation:\n{target}"
        )
        if not response or response.startswith("[Error"):
            raise RuntimeError(response or "the model returned nothing.")
        response = repair_placeholder_case(source, response)
        if not placeholders_match(source, response):
            raise RuntimeError("the suggestion changed a placeholder or tag, so it was discarded. Try again.")
        return [response]
