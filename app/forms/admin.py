from flask_wtf import FlaskForm
from wtforms import PasswordField, StringField, SubmitField
from wtforms.validators import DataRequired, Length, Regexp, ValidationError


class PersonForm(FlaskForm):
    full_name = StringField("Full name", validators=[DataRequired(), Length(max=150)])
    email = StringField(
        "Email",
        validators=[
            DataRequired(),
            Length(max=255),
            Regexp(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", message="Enter a valid email address."),
        ],
    )
    number = StringField("ID number", validators=[DataRequired(), Length(max=30)])
    password = PasswordField("Password", validators=[Length(max=128)])
    submit = SubmitField("Save")

    def __init__(self, *args, is_new=False, number_label="ID number", **kwargs):
        super().__init__(*args, **kwargs)
        self.is_new = is_new
        self.number.label.text = number_label

    def validate_password(self, field):
        value = field.data or ""
        if self.is_new and not value:
            raise ValidationError("Password is required.")
        if value and len(value) < 8:
            raise ValidationError("Password must be at least 8 characters.")