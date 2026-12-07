"""Small OpenGL texture compatibility helpers."""

from OpenGL.GL import (
    GL_LINEAR_MIPMAP_LINEAR,
    GL_TEXTURE_MIN_FILTER,
    glBindTexture,
    glGenerateMipmap,
    glTexParameteri,
)


def get_mipmapped_texture(image):
    """Upload an image before generating its mipmaps.

    Pyglet 2.1's ``ImageData.get_mipmapped_texture`` can call
    ``glGenerateMipmap`` while the new texture still has no level-zero image.
    Mesa correctly rejects that incomplete texture with GL_INVALID_OPERATION.
    ``get_texture`` performs the upload first and works on both old and new
    Pyglet releases.
    """
    texture = image.get_texture()
    glBindTexture(texture.target, texture.id)
    glGenerateMipmap(texture.target)
    glTexParameteri(texture.target, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR)
    return texture
