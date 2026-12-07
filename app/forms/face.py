from flask_wtf import FlaskForm
from wtforms import BooleanField, SubmitField
from wtforms.validators import DataRequired


class ConsentForm(FlaskForm):
    agree = BooleanField(
        "I have read and understood the information above, and I consent to the collection "
        "and use of my face data as described.",
        validators=[DataRequired(message="You must tick this box to continue.")],
    )
    submit = SubmitField("Continue")



class DeleteFaceForm(FlaskForm):
    """Tidak punya kolom: hanya membawa token CSRF untuk halaman konfirmasi hapus."""