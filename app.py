# -*- coding: utf-8 -*-

from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
import pymysql
import os
import uuid # Для генерации LongID

app = Flask(__name__)
app.secret_key = os.urandom(24)

# --- КОНФИГУРАЦИЯ БАЗЫ ДАННЫХ (MySQL) ---
DB_CONFIG = {
    'host': 'localhost', 
    'user': 'root', 
    'password': '88131398486852292007', 
    'db': 'librarydb',
    'cursorclass': pymysql.cursors.DictCursor 
}

def get_connection():
    return pymysql.connect(**DB_CONFIG)

# --- ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ---
def generate_user_id():
    return str(uuid.uuid4().int)[:15]

# --- ФУНКЦИИ ДЛЯ ПОЛУЧЕНИЯ СПИСКОВ АВТОРОВ И ЖАНРОВ (НУЖНЫ ДЛЯ ВЫПАДАЮЩИХ СПИСКОВ) ---
def get_authors_for_select():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT AuthorID, CONCAT(FirstName, ' ', LastName) AS AuthorName FROM authors")
    authors = cursor.fetchall()
    conn.close()
    return authors

def get_genres_for_select():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT GenreID, GenreName FROM genres")
    genres = cursor.fetchall()
    conn.close()
    return genres

# --- МАРШРУТЫ АВТОРИЗАЦИИ И РЕГИСТРАЦИИ ---
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM users WHERE Username = %s AND PasswordHash = %s", (username, password))
        user = cursor.fetchone()
        conn.close()
        if user:
            session['user_id'] = user['UserID']
            session['username'] = user['Username']
            session['role'] = user.get('Role', 'user')
            if session['role'] == 'admin': return redirect(url_for('admin_panel'))
            return redirect(url_for('index'))
        else:
            flash('Неверный логин или пароль', 'error')
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username, password, email = request.form['username'], request.form['password'], request.form.get('email')
        conn = get_connection()
        cursor = conn.cursor()
        # Проверка, существует ли пользователь с таким именем
        cursor.execute("SELECT UserID FROM users WHERE Username = %s", (username,))
        existing_user = cursor.fetchone()
        
        if existing_user:
            flash('Пользователь с таким именем уже существует', 'error')
            conn.close()
            return redirect(url_for('register'))
        
        # Вставляем пользователя с ролью 'user' и LongID
        cursor.execute("INSERT INTO users (Username, PasswordHash, Email, Role, LongID) VALUES (%s, %s, %s, %s, %s)", 
                       (username, password, email, 'user', generate_user_id()))
        conn.commit()
        conn.close()
        flash('Регистрация прошла успешно! Войдите в свой аккаунт.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('Вы вышли из системы', 'info')
    return redirect(url_for('login'))

# --- ОСНОВНОЙ ФУНКЦИОНАЛ (КАТАЛОГ И КОРЗИНА) ---
@app.route('/')
def index():
    if 'user_id' not in session: return redirect(url_for('login'))
    
    conn = get_connection()
    cursor = conn.cursor()
    # Получаем все книги с именами авторов и жанров
    cursor.execute("""
        SELECT b.BookID, b.Title, b.Price, b.PublishYear, 
               CONCAT(a.FirstName, ' ', a.LastName) AS AuthorFullName, 
               g.GenreName
        FROM books b
        LEFT JOIN authors a ON b.AuthorID = a.AuthorID
        LEFT JOIN genres g ON b.GenreID = g.GenreID
    """)
    books = cursor.fetchall()
    
    # Считаем товары в корзине для отображения в шапке
    cursor.execute("SELECT COUNT(*) as count FROM orders WHERE UserID = %s AND Status = 'В корзине'", (session['user_id'],))
    cart_count = cursor.fetchone()['count']
    conn.close()
    
    return render_template('index.html', books=books, cart_count=cart_count)

@app.route('/add_to_cart/<int:book_id>')
def add_to_cart(book_id):
    if 'user_id' not in session:
        flash('Пожалуйста, войдите в систему, чтобы добавить книгу в корзину', 'error')
        return redirect(url_for('login'))
        
    conn = get_connection()
    cursor = conn.cursor()
    # Проверяем, есть ли книга уже в корзине
    cursor.execute("SELECT * FROM orders WHERE UserID = %s AND BookID = %s AND Status = 'В корзине'", (session['user_id'], book_id))
    existing_item = cursor.fetchone()
    
    if existing_item:
        flash('Книга уже в вашей корзине!', 'info')
    else:
        cursor.execute("INSERT INTO orders (UserID, BookID, Status) VALUES (%s, %s, 'В корзине')", 
                       (session['user_id'], book_id))
        conn.commit()
        flash('Книга добавлена в корзину!', 'success')
    conn.close()
    return redirect(url_for('index')) # Возвращаемся на главную страницу

@app.route('/cart')
def view_cart():
    if 'user_id' not in session:
        flash('Пожалуйста, войдите в систему, чтобы посмотреть корзину', 'error')
        return redirect(url_for('login'))

    user_id = session['user_id']
    conn = get_connection()
    cursor = conn.cursor()
    
    # Получаем все книги из корзины пользователя, включая автора
    cursor.execute("""
        SELECT o.OrderID, b.Title, b.Price, 
               CONCAT(a.FirstName, ' ', a.LastName) AS AuthorFullName 
        FROM orders o
        JOIN books b ON o.BookID = b.BookID
        LEFT JOIN authors a ON b.AuthorID = a.AuthorID
        WHERE o.UserID = %s AND o.Status = 'В корзине'
    """, (user_id,))
    cart_items = cursor.fetchall()
    conn.close()
    
    # Подсчитываем общую сумму, обрабатывая возможные None цены
    total_price = 0
    if cart_items:
        for item in cart_items:
            if item['Price'] is not None:
                total_price += item['Price']
            else:
                item['Price'] = 0 # Устанавливаем 0, чтобы избежать ошибок при подсчете

    return render_template('cart.html', cart_items=cart_items, total_price=total_price)

@app.route('/remove_from_cart/<int:order_id>', methods=['POST'])
def remove_from_cart(order_id):
    if 'user_id' not in session:
        flash('Пожалуйста, войдите в систему', 'error')
        return redirect(url_for('login'))
        
    conn = get_connection()
    cursor = conn.cursor()
    # Проверяем, что удаляемый заказ принадлежит текущему пользователю
    cursor.execute("SELECT UserID FROM orders WHERE OrderID = %s", (order_id,))
    order = cursor.fetchone()
    if order and order['UserID'] == session['user_id']:
        cursor.execute("DELETE FROM orders WHERE OrderID = %s", (order_id,))
        conn.commit()
        flash('Книга удалена из корзины.', 'success')
    else:
        flash('Не удалось удалить книгу из корзины.', 'error')
    conn.close()
    return redirect(url_for('view_cart'))

@app.route('/checkout', methods=['POST'])
def checkout():
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'Авторизуйтесь'})

    data = request.get_json()
    order_ids = data.get('ids', [])
    method = data.get('method', 'Доставка') # Доставка или Самовывоз

    if not order_ids:
        return jsonify({'success': False, 'message': 'Корзина пуста'})

    conn = get_connection()
    cursor = conn.cursor()
    
    # Меняем статус заказа на 'Оформлен'
    # Используем динамический запрос для списка ID
    placeholders = ', '.join(['%s'] * len(order_ids))
    sql = f"UPDATE orders SET Status = 'Оформлен' WHERE OrderID IN ({placeholders})"
    
    cursor.execute(sql, tuple(order_ids))
    conn.commit()
    conn.close()
    
    return jsonify({'success': True, 'method': method})

# --- АДМИНИСТРАТИВНАЯ ПАНЕЛЬ ---
@app.route('/admin')
def admin_panel():
    if session.get('role') != 'admin':
        flash('Доступ запрещен', 'error')
        return redirect(url_for('index'))
        
    conn = get_connection()
    cursor = conn.cursor()
    # Получаем все данные книг, включая связанные автора и жанр
    cursor.execute("""
        SELECT b.BookID, b.Title, b.Price, b.PublishYear, 
               CONCAT(a.FirstName, ' ', a.LastName) AS AuthorFullName, 
               g.GenreName, b.AuthorID, b.GenreID
        FROM books b
        LEFT JOIN authors a ON b.AuthorID = a.AuthorID
        LEFT JOIN genres g ON b.GenreID = g.GenreID
    """)
    books = cursor.fetchall()
    
    # Получаем списки для выпадающих меню
    authors = get_authors_for_select()
    genres = get_genres_for_select()
    
    conn.close()
    return render_template('admin.html', books=books, authors=authors, genres=genres)

@app.route('/add_book', methods=['POST'])
def add_book():
    if session.get('role') != 'admin': return redirect(url_for('index'))
    
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO books (Title, Price, AuthorID, GenreID, PublishYear) 
        VALUES (%s, %s, %s, %s, %s)
    """, (request.form['title'], request.form['price'], 
          request.form.get('author_id'), request.form.get('genre_id'), 
          request.form.get('publish_year')))
    conn.commit()
    conn.close()
    flash('Книга успешно добавлена!', 'success')
    return redirect(url_for('admin_panel'))

@app.route('/edit_book/<int:book_id>', methods=['POST'])
def edit_book(book_id):
    # Преобразуем пустые значения в None
    title = request.form.get('title')
    price = request.form.get('price') or 0
    author_id = request.form.get('author_id') or None
    genre_id = request.form.get('genre_id') or None
    year = request.form.get('publish_year') or None

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE books 
        SET Title = %s, Price = %s, AuthorID = %s, GenreID = %s, PublishYear = %s
        WHERE BookID = %s
    """, (title, price, author_id, genre_id, year, book_id))
    conn.commit()
    conn.close()
    return redirect(url_for('admin_panel'))

@app.route('/delete_book/<int:book_id>', methods=['POST'])
def delete_book(book_id):
    if session.get('role') != 'admin': return redirect(url_for('index'))
    
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM books WHERE BookID = %s", (book_id,))
    conn.commit()
    conn.close()
    flash('Книга успешно удалена!', 'success')
    return redirect(url_for('admin_panel'))

if __name__ == '__main__':
    app.run(debug=True)